"""Reseed the database from data/: npm run seed."""

from backend import db

if __name__ == "__main__":
    db.init(reset=True)
    print(f"Reseeded {db.engine().dialect.name} from data/")
