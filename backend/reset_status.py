import auth_core as c
k = c.connect()
k.execute("update users set onboarding_status='hr_review_pending', odoo_employee_id=NULL, employee_created_at=NULL where email=?", ("anuciya03@gmail.com",))
k.commit()