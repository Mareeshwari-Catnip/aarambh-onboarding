"""Create an IT team account for Aarambh.

IT users cannot sign up on the website. An administrator creates them here.
Run from the backend folder:
    python create_it.py
"""
import getpass
import sys

import auth_core as core


def main() -> None:
    core.init_db()
    print("Create an IT team account for Aarambh\n")
    full_name = input("Full name : ").strip()
    email = input("Work email: ").strip()
    mobile = input("Mobile    : ").strip()
    password = getpass.getpass("Password  : ")
    confirm = getpass.getpass("Confirm   : ")

    if password != confirm:
        sys.exit("Passwords do not match. Nothing was created.")
    try:
        user = core.signup(full_name, email, mobile, password, role="it")
    except core.AuthError as err:
        sys.exit(f"Could not create the account: {err.message}")
    print(f"\nIT account created for {user['email']}. Sign in on the IT team tab of the login page.")


if __name__ == "__main__":
    main()
