"""Explicit, safe command for inserting the LabNexus demonstration dataset."""

from app.database import SessionLocal, initialize_database
from app.services.seed_data import seed_demo_data


def main() -> None:
    initialize_database(demo_mode=False)
    with SessionLocal() as session:
        counts = seed_demo_data(session)
    print("LabNexus demonstration records (fictional sample data):")
    for key, value in counts.items():
        print(f"- {key.replace('_', ' ')}: {value}")


if __name__ == "__main__":
    main()
