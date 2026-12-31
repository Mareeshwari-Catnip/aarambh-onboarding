"""Create an HR account for the Aarambh dashboard.

HR users cannot sign up on the website (that would let anyone become HR),
so an administrator creates them here.

Run from the backend folder:
    python create_hr.py
"""
import getpass
import sys

import auth_core as core


def main() -> None:
    core.init_db()
    print("Create an HR account for Aarambh\n")
    full_name = input("Full name : ").strip()
    email = input("Work email: ").strip()
    mobile = input("Mobile    : ").strip()
    password = getpass.getpass("Password  : ")
    confirm = getpass.getpass("Confirm   : ")

    if password != confirm:
        sys.exit("Passwords do not match. Nothing was created.")
    try:
        user = core.signup(full_name, email, mobile, password, role="hr")
    except core.AuthError as err:
        sys.exit(f"Could not create the account: {err.message}")
    print(f"\nHR account created for {user['email']}. Sign in on the HR tab of the login page.")


if __name__ == "__main__":
    main()
