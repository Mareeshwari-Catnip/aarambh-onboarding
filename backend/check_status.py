import auth_core as c
for r in c.connect().execute("select id, email, onboarding_status, odoo_employee_id from users where role='candidate'"):
    print(dict(r))