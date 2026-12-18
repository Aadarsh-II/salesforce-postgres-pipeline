"""
Dummy Data Generator for Salesforce CRM
Generates realistic CRM Account, Contact, and Opportunity records.
Can directly populate the local mock database or post to any Salesforce REST API.
"""

import json
import random
import os
from datetime import datetime, timedelta, timezone

SAMPLE_ACCOUNTS = [
    {
        "Name": "Apex Cloud Systems",
        "Type": "Customer - Direct",
        "Industry": "Technology",
        "AnnualRevenue": 18500000.0,
        "Phone": "+1-415-555-0101",
        "Website": "https://apexcloud.example.com",
        "BillingCity": "San Francisco",
        "BillingState": "CA",
        "BillingCountry": "USA"
    },
    {
        "Name": "Nexus Health Diagnostics",
        "Type": "Customer - Channel",
        "Industry": "Healthcare",
        "AnnualRevenue": 42000000.0,
        "Phone": "+1-617-555-0142",
        "Website": "https://nexushealth.example.com",
        "BillingCity": "Boston",
        "BillingState": "MA",
        "BillingCountry": "USA"
    },
    {
        "Name": "BlueWave Capital Partners",
        "Type": "Customer - Direct",
        "Industry": "Finance",
        "AnnualRevenue": 95000000.0,
        "Phone": "+1-212-555-0199",
        "Website": "https://bluewavecap.example.com",
        "BillingCity": "New York",
        "BillingState": "NY",
        "BillingCountry": "USA"
    },
    {
        "Name": "Quantum Robotics Inc",
        "Type": "Prospect",
        "Industry": "Manufacturing",
        "AnnualRevenue": 12000000.0,
        "Phone": "+1-512-555-0177",
        "Website": "https://quantumrobotics.example.com",
        "BillingCity": "Austin",
        "BillingState": "TX",
        "BillingCountry": "USA"
    },
    {
        "Name": "Horizon Media Group",
        "Type": "Customer - Channel",
        "Industry": "Media",
        "AnnualRevenue": 28000000.0,
        "Phone": "+1-310-555-0133",
        "Website": "https://horizonmedia.example.com",
        "BillingCity": "Los Angeles",
        "BillingState": "CA",
        "BillingCountry": "USA"
    },
    {
        "Name": "GreenTerra Agrotech",
        "Type": "Prospect",
        "Industry": "Agriculture",
        "AnnualRevenue": 8500000.0,
        "Phone": "+1-312-555-0188",
        "Website": "https://greenterra.example.com",
        "BillingCity": "Chicago",
        "BillingState": "IL",
        "BillingCountry": "USA"
    },
    {
        "Name": "Vanguard Logistics Global",
        "Type": "Customer - Direct",
        "Industry": "Transportation",
        "AnnualRevenue": 64000000.0,
        "Phone": "+1-206-555-0165",
        "Website": "https://vanguardlogistics.example.com",
        "BillingCity": "Seattle",
        "BillingState": "WA",
        "BillingCountry": "USA"
    },
    {
        "Name": "Solaria Renewable Energy",
        "Type": "Customer - Direct",
        "Industry": "Energy",
        "AnnualRevenue": 31000000.0,
        "Phone": "+1-303-555-0122",
        "Website": "https://solariaenergy.example.com",
        "BillingCity": "Denver",
        "BillingState": "CO",
        "BillingCountry": "USA"
    }
]

CONTACT_TEMPLATES = [
    ("Sarah", "Connor", "VP of Operations", "sconnor@{domain}"),
    ("Michael", "Chang", "Director of IT", "mchang@{domain}"),
    ("Elena", "Rostova", "Chief Information Officer", "erostova@{domain}"),
    ("David", "Kowalski", "Procurement Lead", "dkowalski@{domain}"),
    ("Amara", "Okafor", "Head of Engineering", "aokafor@{domain}")
]

OPP_STAGES = [
    ("Prospecting", 0.1),
    ("Qualification", 0.25),
    ("Needs Analysis", 0.4),
    ("Value Proposition", 0.6),
    ("Negotiation/Review", 0.8),
    ("Closed Won", 1.0)
]

def mock_id(object_name, number):
    prefixes = {"Account": "001", "Contact": "003", "Opportunity": "006", "Lead": "00Q"}
    return f"{prefixes.get(object_name, '999')}{number:012d}AAA"


def generate_crm_data(count=8):
    now = datetime.now(timezone.utc)
    accounts = []
    contacts = []
    opportunities = []

    for i, base_acc in enumerate(SAMPLE_ACCOUNTS[:count]):
        acc_id = mock_id("Account", i+1)
        created_dt = (now - timedelta(days=random.randint(30, 365))).strftime("%Y-%m-%dT%H:%M:%S.000+0000")
        modified_dt = (now - timedelta(days=random.randint(0, 20))).strftime("%Y-%m-%dT%H:%M:%S.000+0000")

        acc_record = {
            "attributes": {
                "type": "Account",
                "url": f"/services/data/v59.0/sobjects/Account/{acc_id}"
            },
            "Id": acc_id,
            "Name": base_acc["Name"],
            "Type": base_acc["Type"],
            "Industry": base_acc["Industry"],
            "AnnualRevenue": base_acc["AnnualRevenue"],
            "Phone": base_acc["Phone"],
            "Website": base_acc["Website"],
            "BillingCity": base_acc["BillingCity"],
            "BillingState": base_acc["BillingState"],
            "BillingCountry": base_acc["BillingCountry"],
            "CreatedDate": created_dt,
            "LastModifiedDate": modified_dt
        }
        accounts.append(acc_record)

        # Domain for contacts
        domain = base_acc["Website"].replace("https://", "").replace("http://", "").split("/")[0]

        # Generate 1-2 Contacts per Account
        num_contacts = random.randint(1, 2)
        for c_idx in range(num_contacts):
            ct = random.choice(CONTACT_TEMPLATES)
            c_id = mock_id("Contact", len(contacts)+1)
            contacts.append({
                "attributes": {
                    "type": "Contact",
                    "url": f"/services/data/v59.0/sobjects/Contact/{c_id}"
                },
                "Id": c_id,
                "AccountId": acc_id,
                "FirstName": ct[0],
                "LastName": ct[1],
                "Title": ct[2],
                "Email": ct[3].format(domain=domain),
                "Phone": base_acc["Phone"],
                "CreatedDate": created_dt,
                "LastModifiedDate": modified_dt
            })

        # Generate 1-2 Opportunities per Account
        num_opps = random.randint(1, 2)
        for o_idx in range(num_opps):
            stage_name, prob = random.choice(OPP_STAGES)
            amount = round(random.uniform(25000, 500000), 2)
            close_dt = (now + timedelta(days=random.randint(-15, 60))).strftime("%Y-%m-%d")
            opp_id = mock_id("Opportunity", len(opportunities)+1)
            opportunities.append({
                "attributes": {
                    "type": "Opportunity",
                    "url": f"/services/data/v59.0/sobjects/Opportunity/{opp_id}"
                },
                "Id": opp_id,
                "AccountId": acc_id,
                "Name": f"{base_acc['Name']} - Expansion Project {o_idx+1}",
                "StageName": stage_name,
                "Amount": amount,
                "Probability": prob,
                "CloseDate": close_dt,
                "CreatedDate": created_dt,
                "LastModifiedDate": modified_dt
            })

    return {
        "Account": accounts,
        "Contact": contacts,
        "Opportunity": opportunities,
        "Lead": []
    }

def seed_mock_file(output_path=None):
    if output_path is None:
        output_path = os.path.join(os.path.dirname(__file__), "salesforce_mock_data.json")
    data = generate_crm_data()
    with open(output_path, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Successfully generated dummy CRM data at: {output_path}")
    print(f" - Accounts: {len(data['Account'])}")
    print(f" - Contacts: {len(data['Contact'])}")
    print(f" - Opportunities: {len(data['Opportunity'])}")
    return data

if __name__ == "__main__":
    seed_mock_file()
