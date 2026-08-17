import os
import sys

sys.path.insert(
    0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
)

from ese import WorldBuilder

DB_PATH = "examples/plan/planned_world.db"

if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

(
    WorldBuilder()
    .add_good(1, "energy", "raw_material", 1)
    .add_good(2, "steel", "raw_material", 1)
    .add_good(3, "machine", "consumer", 1)
    .add_firm(
        101,
        500.0,
        capacity=30.0,
        labels=["energy"],
        inventory={1: 5.0},
        employees=[1, 2, 3],
    )
    .add_firm(
        102,
        500.0,
        capacity=50.0,
        labels=["steel"],
        inventory={1: 5.0, 2: 3.0},
        employees=[4, 5, 6],
    )
    .add_firm(
        103,
        500.0,
        capacity=120.0,
        labels=["machine"],
        inventory={1: 3.0, 2: 5.0, 3: 5.0},
        employees=[7, 8, 9],
    )
    .add_household(
        1, 60.0, reservation_wage=6.0, is_employed=True, employer_firm_id=101
    )
    .add_household(
        2, 70.0, reservation_wage=7.0, is_employed=True, employer_firm_id=101
    )
    .add_household(
        3, 80.0, reservation_wage=8.0, is_employed=True, employer_firm_id=101
    )
    .add_household(
        4, 65.0, reservation_wage=7.0, is_employed=True, employer_firm_id=102
    )
    .add_household(
        5, 75.0, reservation_wage=8.0, is_employed=True, employer_firm_id=102
    )
    .add_household(
        6, 85.0, reservation_wage=9.0, is_employed=True, employer_firm_id=102
    )
    .add_household(
        7, 70.0, reservation_wage=7.0, is_employed=True, employer_firm_id=103
    )
    .add_household(
        8, 85.0, reservation_wage=8.0, is_employed=True, employer_firm_id=103
    )
    .add_household(
        9, 100.0, reservation_wage=10.0, is_employed=True, employer_firm_id=103
    )
    .add_household(10, 50.0, reservation_wage=5.0)
    .add_government(201, 5000.0, tax_rate=0.1, unemployment_benefit=3.0)
    .save(DB_PATH)
)

print(f"Created {DB_PATH}")
