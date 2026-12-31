
import os
import requests
from dotenv import load_dotenv

load_dotenv()

ODOO_URL = os.getenv("ODOO_URL", "").rstrip("/")
ODOO_DB = os.getenv("ODOO_DB")
ODOO_API_KEY = os.getenv("ODOO_API_KEY")


def odoo_request(model, method, payload):
    if not all([ODOO_URL, ODOO_DB, ODOO_API_KEY]):
        raise ValueError("Missing Odoo configuration in .env")

    url = f"{ODOO_URL}/json/2/{model}/{method}"

    headers = {
        "Authorization": f"bearer {ODOO_API_KEY}",
        "Content-Type": "application/json",
        "X-Odoo-Database": ODOO_DB,
        "User-Agent": "Aarambh-Onboarding"
    }

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=30
    )

    if not response.ok:
     print("\n========== ODOO API ERROR ==========")
     print("URL:", url)
     print("Status:", response.status_code)
     print("Response:", response.text)
     print("====================================\n")

    response.raise_for_status()

    return response.json()


def test_odoo_connection():
    departments = odoo_request(
        "hr.department",
        "search_read",
        {
            "domain": [],
            "fields": ["id", "name"],
            "limit": 100
        }
    )
    
    print("Odoo connection successful!")
    print("Existing departments:")

    for department in departments:
        print(department["id"], department["name"])


def get_existing_job_positions():
    jobs = odoo_request(
        "hr.job",
        "search_read",
        {
            "domain": [],
            "fields": ["id", "name", "department_id"],
            "limit": 100
        }
    )

    print("\nExisting job positions:")

    for job in jobs:
        department = job.get("department_id")
        department_name = department[1] if department else "Not assigned"

        print(
            f"ID: {job['id']} | "
            f"Position: {job['name']} | "
            f"Department: {department_name}"
        )

def inspect_existing_employees():

    # Inspect employee fields
    fields = odoo_request(
        "hr.employee",
        "fields_get",
        {
            "allfields": [
                "name",
                "work_email",
                "mobile_phone",
                "department_id",
                "job_id",
                "parent_id",
                "identification_id",
                "company_id",
                "first_contract_date"
            ],
            "attributes": [
                "string",
                "type",
                "required",
                "readonly"
            ]
        }
    )

    print("\n========== EMPLOYEE FIELDS ==========")

    for field_name, details in fields.items():
        print(
            f"{field_name}: "
            f"{details.get('string')} | "
            f"Type: {details.get('type')} | "
            f"Readonly: {details.get('readonly')}"
        )

    # Inspect contract fields for joining date
    try:
        contract_fields = odoo_request(
            "hr.contract",
            "fields_get",
            {
                "allfields": [
                    "name",
                    "employee_id",
                    "date_start",
                    "date_end",
                    "state"
                ],
                "attributes": [
                    "string",
                    "type",
                    "required",
                    "readonly"
                ]
            }
        )

        print("\n========== CONTRACT FIELDS ==========")

        for field_name, details in contract_fields.items():
            print(
                f"{field_name}: "
                f"{details.get('string')} | "
                f"Type: {details.get('type')} | "
                f"Readonly: {details.get('readonly')}"
            )

    except Exception as exc:
        print("\nContract field inspection unavailable:", exc)

    employee_count = odoo_request(
        "hr.employee",
        "search_count",
        {"domain": []}
    )

    print("\nTotal existing employees:", employee_count)

def find_employee_duplicates(email=None, mobile=None):
    conditions = []

    if email:
        conditions.append(["work_email", "=ilike", email.strip()])

    if mobile:
        conditions.append(["mobile_phone", "=", mobile.strip()])

    if not conditions:
        raise ValueError("Email or mobile number is required.")

    domain = conditions

    if len(conditions) == 2:
        domain = ["|"] + conditions

    employees = odoo_request(
        "hr.employee",
        "search_read",
        {
            "domain": domain,
            "fields": ["id", "name", "work_email", "mobile_phone"],
            "limit": 10
        }
    )

    return employees
def create_employee(employee_data: dict) -> int:
    required_fields = ["name", "work_email", "mobile_phone"]

    for field in required_fields:
        value = employee_data.get(field)
        if not value or not str(value).strip():
            raise ValueError(f"Missing mandatory field: {field}")

    vals = {
        "name": employee_data["name"].strip(),
        "work_email": employee_data["work_email"].strip(),
        "mobile_phone": employee_data["mobile_phone"].strip(),
    }

    result = odoo_request(
        "hr.employee",
        "create",
        {
            "vals_list": [vals]
        }
    )

    if isinstance(result, list) and len(result) == 1:
        result = result[0]

    if not isinstance(result, int) or result <= 0:
        raise RuntimeError(f"Invalid Odoo employee ID: {result}")

    return result

def update_employee_assignment(
    employee_id: int,
    department_id: int,
    job_id: int,
    manager_id: int = None
):
    """
    Update department, job position and reporting manager
    for an existing Odoo employee.
    """

    # Validate IDs
    if employee_id <= 0 or department_id <= 0 or job_id <= 0:
        raise ValueError("Employee, department and job IDs must be positive.")

    if manager_id is not None and manager_id <= 0:
        raise ValueError("Manager ID must be positive.")

    if manager_id == employee_id:
        raise ValueError("An employee cannot be their own manager.")

    # Verify employee exists
    employee = odoo_request(
        "hr.employee",
        "search_read",
        {
            "domain": [["id", "=", employee_id]],
            "fields": ["id", "name"],
            "limit": 1
        }
    )

    if not employee:
        raise ValueError("Employee not found in Odoo.")

    # Verify department exists
    department = odoo_request(
        "hr.department",
        "search_read",
        {
            "domain": [["id", "=", department_id]],
            "fields": ["id", "name"],
            "limit": 1
        }
    )

    if not department:
        raise ValueError("Department not found in Odoo.")

    # Verify job position exists
    job = odoo_request(
        "hr.job",
        "search_read",
        {
            "domain": [["id", "=", job_id]],
            "fields": ["id", "name", "department_id"],
            "limit": 1
        }
    )

    if not job:
        raise ValueError("Job position not found in Odoo.")

    # Check whether the job belongs to another department
    job_department = job[0].get("department_id")

    if job_department and job_department[0] != department_id:
        raise ValueError(
            "Selected job position belongs to a different department."
        )

    # Verify reporting manager, if provided
    if manager_id is not None:
        manager = odoo_request(
            "hr.employee",
            "search_read",
            {
                "domain": [["id", "=", manager_id]],
                "fields": ["id", "name"],
                "limit": 1
            }
        )

        if not manager:
            raise ValueError("Reporting manager not found in Odoo.")

    # Prepare update values
    vals = {
        "department_id": department_id,
        "job_id": job_id
    }

    if manager_id is not None:
        vals["parent_id"] = manager_id

    # Update existing employee (do not create a new one)
    result = odoo_request(
        "hr.employee",
        "write",
        {
            "ids": [employee_id],
            "vals": vals
        }
    )

    if result is not True:
        raise RuntimeError(
            f"Odoo employee update was not successful: {result}"
        )

    return {
        "success": True,
        "employee_id": employee_id,
        "department_id": department_id,
        "job_id": job_id,
        "manager_id": manager_id,
        "message": "Employee assignment updated successfully."
    }

def inspect_hr_models():
    models = odoo_request(
        "ir.model",
        "search_read",
        {
            "domain": [
                "|",
                ["model", "ilike", "contract"],
                ["model", "ilike", "employee"]
            ],
            "fields": ["model", "name"],
            "limit": 100
        }
    )

    print("\n========== INSTALLED HR MODELS ==========")

    for item in models:
        print(item["model"], "|", item["name"])

if __name__ == "__main__":
    test_odoo_connection()
    get_existing_job_positions()
    inspect_existing_employees()
    inspect_hr_models()
    