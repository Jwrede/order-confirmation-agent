namespace oca;

// Purchasing data of a fictitious buyer. Field names follow the SAP S/4HANA purchase order and
// supplier confirmation APIs loosely (API_PURCHASEORDER_PROCESS_SRV, API_SUPPLIERCONFIRMATION).
entity Suppliers {
  key ID   : String(10);
      name : String(100);
}

entity PurchaseOrders {
  key ID        : String(10);
      supplier  : Association to Suppliers;
      orderDate : Date;
      currency  : String(3);
      items     : Composition of many PurchaseOrderItems on items.po = $self;
}

entity PurchaseOrderItems {
  key po                 : Association to PurchaseOrders;
  key itemNo             : Integer;
      description        : String(200);
      supplierPartNo     : String(40);
      unit               : String(3);      // UN/ECE Rec 20
      quantity           : Decimal(13, 3);
      netPrice           : Decimal(15, 4); // per 1 unit, after agreed discounts
      deliveryDate       : Date;           // requested delivery date
      confirmationStatus : String(12) default 'open'; // open | in_review | confirmed | rejected
      confirmedQuantity  : Decimal(13, 3);
      confirmedDate      : Date;           // latest confirmed delivery date
}

entity SupplierConfirmations {
  key ID             : String(36);
      supplier       : Association to Suppliers;
      po             : Association to PurchaseOrders;
      documentNumber : String(40);        // the supplier's order confirmation number
      status         : String(10);        // posted | review | rejected
      deviations     : LargeString;       // JSON [{item, kind, detail}] computed by the ERP on create
      reviewReason   : String(500);       // set by the agent when it wants a buyer to look
      createdBy      : String(40);
      createdAt      : Timestamp;
      decidedBy      : String(40);
      decidedAt      : Timestamp;
      decisionNote   : String(500);
      lines          : Composition of many SupplierConfirmationLines on lines.confirmation = $self;
}

// one schedule line of the confirmation: an order item can have several (split delivery)
entity SupplierConfirmationLines {
  key confirmation   : Association to SupplierConfirmations;
  key lineNo         : Integer;
      poItemNo       : Integer;           // null = line not on the order (freight, surcharge)
      supplierPartNo : String(40);
      description    : String(200);
      unit           : String(3);
      price          : Decimal(15, 4);    // as stated by the supplier, per priceUnit, before discount
      priceUnit      : Decimal(9, 0);
      discountPct    : Decimal(5, 2);
      quantity       : Decimal(13, 3);
      date           : Date;
      week           : String(8);         // ISO week '2027-W07' when only a week is confirmed
      asOrdered      : Boolean;           // "delivery date as ordered"
      rejected       : Boolean;           // supplier cannot deliver this item
}
