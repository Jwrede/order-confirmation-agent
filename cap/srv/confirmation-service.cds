using oca as db from '../db/schema';

// OData V4 service at /odata/v4/confirmation. Tolerance check and authorization live here, in the
// ERP, independent of what the agent decides:
//   ConfirmationAgent : read orders; create supplier confirmations. The ERP posts a confirmation
//                       only if it finds no deviation and the agent gave no review reason;
//                       otherwise it stays in review. The agent cannot change order items.
//   Buyer             : read everything; accept or reject confirmations in review.
@requires: 'authenticated-user'
service ConfirmationService @(path: '/odata/v4/confirmation') {

  @readonly @restrict: [{ grant: 'READ', to: ['ConfirmationAgent', 'Buyer'] }]
  entity Suppliers          as projection on db.Suppliers;

  @readonly @restrict: [{ grant: 'READ', to: ['ConfirmationAgent', 'Buyer'] }]
  entity PurchaseOrders     as projection on db.PurchaseOrders;

  @readonly @restrict: [{ grant: 'READ', to: ['ConfirmationAgent', 'Buyer'] }]
  entity PurchaseOrderItems as projection on db.PurchaseOrderItems;

  @restrict: [
    { grant: ['READ', 'CREATE'], to: 'ConfirmationAgent' },
    { grant: ['READ', 'accept', 'reject'], to: 'Buyer' }
  ]
  entity SupplierConfirmations as projection on db.SupplierConfirmations actions {
    action accept(note : String) returns SupplierConfirmations;
    action reject(note : String) returns SupplierConfirmations;
  };

  @readonly @restrict: [{ grant: 'READ', to: ['ConfirmationAgent', 'Buyer'] }]
  entity SupplierConfirmationLines as projection on db.SupplierConfirmationLines;
}
