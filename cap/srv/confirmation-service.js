// Supplier confirmation rules of the ERP. They hold for every caller, so an agent cannot bypass them
// by calling the OData API directly. The tolerance policy is the same as src/oca/policy.py
// (tests/test_erp.py checks both against the true values of every case).
const cds = require('@sap/cds')

const PRICE_TOLERANCE = Number(process.env.PRICE_TOLERANCE_PCT || 1) / 100
const EARLY_DAYS = Number(process.env.EARLY_DAYS || 5)
const DAY = 86400000

const isoDate = d => new Date(d + 'T00:00:00Z')
const fmt = t => new Date(t).toISOString().slice(0, 10)

// '2027-W07' -> Friday of that ISO week (a week-only confirmation counts as its last working day)
function weekFriday(week) {
  const m = /^(\d{4})-W(\d{2})$/.exec(week || '')
  if (!m) return null
  const jan4 = Date.UTC(Number(m[1]), 0, 4)
  const isoDay = (new Date(jan4).getUTCDay() + 6) % 7 // Monday = 0
  return jan4 - isoDay * DAY + (Number(m[2]) - 1) * 7 * DAY + 4 * DAY
}

function effectiveDate(row, requested) {
  if (row.asOrdered) return requested
  if (row.date) return isoDate(row.date).getTime()
  if (row.week) return weekFriday(row.week)
  return null
}

function deviations(items, rows) {
  const out = []
  const add = (item, kind, detail) => {
    if (!out.some(d => d.item === item && d.kind === kind)) out.push({ item, kind, detail })
  }
  const known = new Set(items.map(i => i.itemNo))
  for (const r of rows) {
    if (r.poItemNo === null || r.poItemNo === undefined) add(null, 'extra', `line ${r.lineNo} (${r.description || r.supplierPartNo || 'no text'}) is not on the order`)
    else if (!known.has(r.poItemNo)) add(null, 'unknown_item', `line ${r.lineNo} refers to item ${r.poItemNo}, which is not on the order`)
  }
  for (const it of items) {
    const no = it.itemNo
    const mine = rows.filter(r => r.poItemNo === no)
    if (!mine.length) { add(no, 'unconfirmed', 'item is not in the confirmation'); continue }
    if (mine.some(r => r.rejected)) { add(no, 'rejected', 'supplier cannot deliver'); continue }
    for (const r of mine) {
      const part = (r.supplierPartNo || '').replace(/ /g, '').toUpperCase()
      if (part && part !== it.supplierPartNo.toUpperCase()) add(no, 'substitute', `confirmed ${r.supplierPartNo}, ordered ${it.supplierPartNo}`)
      if ((r.unit || '') !== it.unit) add(no, 'unit', `confirmed in ${r.unit}, ordered in ${it.unit}`)
      if (r.price === null || r.price === undefined) { add(no, 'price', 'no price confirmed'); continue }
      const net = Number(r.price) * (1 - Number(r.discountPct || 0) / 100) / Number(r.priceUnit || 1)
      const dev = (net - Number(it.netPrice)) / Number(it.netPrice)
      if (Math.abs(dev) > PRICE_TOLERANCE + 1e-9) add(no, 'price', `net ${net.toFixed(4)} per unit is ${(dev * 100).toFixed(1)} % from order price ${Number(it.netPrice)}`)
    }
    const qty = mine.reduce((s, r) => s + Number(r.quantity || 0), 0)
    if (Math.abs(qty - Number(it.quantity)) > 1e-6) add(no, 'quantity', `confirmed ${qty}, ordered ${Number(it.quantity)}`)
    const req = isoDate(it.deliveryDate).getTime()
    for (const r of mine) {
      const d = effectiveDate(r, req)
      if (d === null) add(no, 'date', 'no delivery date confirmed')
      else if (d > req) add(no, 'date', `delivery ${fmt(d)}${r.week ? ` (end of ${r.week})` : ''} is after requested ${it.deliveryDate}`)
      else if ((req - d) / DAY > EARLY_DAYS) add(no, 'date', `delivery ${fmt(d)} is more than ${EARLY_DAYS} days before requested ${it.deliveryDate}`)
    }
  }
  return out.sort((a, b) => (a.item === null) - (b.item === null) || (a.item || 0) - (b.item || 0) || a.kind.localeCompare(b.kind))
}

module.exports = class ConfirmationService extends cds.ApplicationService {
  init() {
    const { SupplierConfirmations } = this.entities
    const db = cds.entities('oca')

    // writes the confirmed values to the order items (what the buyer sees in the order afterwards)
    const applyToOrder = async (conf, lines) => {
      const items = await SELECT.from(db.PurchaseOrderItems).where({ po_ID: conf.po_ID })
      for (const it of items) {
        const mine = lines.filter(l => l.poItemNo === it.itemNo)
        if (!mine.length) continue
        if (mine.some(l => l.rejected)) {
          await UPDATE(db.PurchaseOrderItems).set({ confirmationStatus: 'rejected', confirmedQuantity: 0, confirmedDate: null }).where({ po_ID: it.po_ID, itemNo: it.itemNo })
          continue
        }
        const req = isoDate(it.deliveryDate).getTime()
        const dates = mine.map(l => effectiveDate(l, req)).filter(d => d !== null)
        await UPDATE(db.PurchaseOrderItems).set({
          confirmationStatus: 'confirmed',
          confirmedQuantity: mine.reduce((s, l) => s + Number(l.quantity || 0), 0),
          confirmedDate: dates.length ? fmt(Math.max(...dates)) : null
        }).where({ po_ID: it.po_ID, itemNo: it.itemNo })
      }
    }

    this.before('CREATE', SupplierConfirmations, async req => {
      const d = req.data
      for (const f of ['status', 'deviations', 'decidedBy', 'decidedAt', 'decisionNote', 'createdAt']) delete d[f]
      if (!d.ID) d.ID = cds.utils.uuid()
      d.createdBy = req.user.id
      d.createdAt = new Date().toISOString()
      const po = await SELECT.one.from(db.PurchaseOrders).where({ ID: d.po_ID })
      if (!po) return req.reject(400, `purchase order ${d.po_ID} not found`)
      if (d.supplier_ID && d.supplier_ID !== po.supplier_ID) return req.reject(400, `purchase order ${po.ID} belongs to supplier ${po.supplier_ID}, not ${d.supplier_ID}`)
      d.supplier_ID = po.supplier_ID
      if (!d.documentNumber) return req.reject(400, 'documentNumber is required')
      const dup = await SELECT.one.from(db.SupplierConfirmations)
        .where({ supplier_ID: po.supplier_ID, documentNumber: d.documentNumber, status: { '!=': 'rejected' } })
      if (dup) return req.reject(409, `duplicate: confirmation ${d.documentNumber} of ${po.supplier_ID} already exists (status ${dup.status})`)
      if (!Array.isArray(d.lines) || !d.lines.length) return req.reject(400, 'a confirmation needs at least one line')
      d.lines.forEach((l, i) => { l.lineNo = i + 1 })
      const items = await SELECT.from(db.PurchaseOrderItems).where({ po_ID: po.ID }).orderBy('itemNo')
      const devs = deviations(items, d.lines)
      d.deviations = JSON.stringify(devs)
      d.status = devs.length || d.reviewReason ? 'review' : 'posted'
    })

    this.after('CREATE', SupplierConfirmations, async (res, req) => {
      const d = req.data
      if (d.status === 'posted') await applyToOrder(d, d.lines)
      else await UPDATE(db.PurchaseOrderItems).set({ confirmationStatus: 'in_review' }).where({ po_ID: d.po_ID, confirmationStatus: 'open' })
    })

    const decide = async (req, status) => {
      const ID = keyOf(req)
      const conf = await SELECT.one.from(db.SupplierConfirmations).where({ ID })
      if (!conf) return req.reject(404, `confirmation ${ID} not found`)
      if (conf.status !== 'review') return req.reject(409, `confirmation ${ID} is ${conf.status}, only confirmations in review can be decided`)
      if (!req.data.note) return req.reject(400, 'a note is required')
      await UPDATE(db.SupplierConfirmations, ID).with({ status, decidedBy: req.user.id, decidedAt: new Date().toISOString(), decisionNote: req.data.note })
      if (status === 'posted') {
        const lines = await SELECT.from(db.SupplierConfirmationLines).where({ confirmation_ID: ID })
        await applyToOrder(conf, lines)
      } else {
        await UPDATE(db.PurchaseOrderItems).set({ confirmationStatus: 'open' }).where({ po_ID: conf.po_ID, confirmationStatus: 'in_review' })
      }
      return SELECT.one.from(db.SupplierConfirmations).where({ ID })
    }
    this.on('accept', SupplierConfirmations, req => decide(req, 'posted'))
    this.on('reject', SupplierConfirmations, req => decide(req, 'rejected'))

    return super.init()
  }
}

function keyOf(req) {
  const p = req.params[0]
  return typeof p === 'object' ? p.ID : p
}

module.exports.deviations = deviations
