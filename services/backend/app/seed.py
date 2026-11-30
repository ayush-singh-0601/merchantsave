from .models import Device, Merchant

# Initial synthetic accounts. Existing account state is preserved on restart.
MERCHANTS = [
    ('price', 'Rahul Kirana Store', 45, 'hinglish'),
    ('broken', 'Meena Tea Corner', 120, 'en'),
    ('billing', 'Asha General Stores', 210, 'en'),
    ('cancel', 'Vikram Mobile Shop', 95, 'hinglish'),
    ('hinglish', 'Sana Bakery', 30, 'hi'),
    ('no-offer', 'Gupta Wholesale', 900, 'en'),
    ('multiple', 'Patel Supermart', 170, 'en'),
    ('closed', 'Ravi Stationery', 0, 'en'),
    ('wrong', 'Nisha Florist', 80, 'en'),
    ('optout', 'Deepak Hardware', 100, 'en'),
]


def seed(db):
    for index, (account_type, name, transactions, language) in enumerate(MERCHANTS, 1):
        merchant_id = f'M_DEMO_{1000 + index}'
        if db.get(Merchant, merchant_id):
            continue
        db.add(Merchant(id=merchant_id, display_name=name, scenario_id=account_type,
                        monthly_transactions=transactions, language_preference=language,
                        business_status='closed' if account_type == 'closed' else 'active'))
        db.flush()
        for counter in range(2 if account_type == 'multiple' else 1):
            db.add(Device(id=f'SB_DEMO_{index:02}_{counter + 1}', merchant_id=merchant_id,
                          label=f'Counter {counter + 1}', rental_inr=99,
                          health='battery_fault' if account_type == 'broken' else 'unknown'))
    db.flush()
