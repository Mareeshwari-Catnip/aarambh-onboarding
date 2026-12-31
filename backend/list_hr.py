import auth_core as c

for r in c.connect().execute(
    "select id, full_name, email, role from users where role = 'hr'"
):
    print(dict(r))