from datetime import datetime, timedelta

from werkzeug.security import generate_password_hash, check_password_hash

from database import db


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    roll_number = db.Column(db.String(50), nullable=True)
    role = db.Column(db.String(20), nullable=False, default="student")  # student, librarian, admin
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    is_active = db.Column(db.Boolean, default=True)

    borrow_records = db.relationship("BorrowRecord", back_populates="student", lazy=True)

    def set_password(self, password: str) -> None:
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)


class Book(db.Model):
    __tablename__ = "books"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    author = db.Column(db.String(120), nullable=False)
    category = db.Column(db.String(120), nullable=False)
    total_copies = db.Column(db.Integer, nullable=False, default=1)
    available_copies = db.Column(db.Integer, nullable=False, default=1)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    borrow_records = db.relationship("BorrowRecord", back_populates="book", lazy=True)


class BorrowRecord(db.Model):
    __tablename__ = "borrow_records"

    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id"), nullable=False)

    status = db.Column(
        db.String(20),
        nullable=False,
        default="PENDING",  # PENDING, APPROVED, REJECTED, BORROWED, RETURNED
    )
    requested_at = db.Column(db.DateTime, default=datetime.utcnow)
    approved_at = db.Column(db.DateTime, nullable=True)
    due_date = db.Column(db.DateTime, nullable=True)
    returned_at = db.Column(db.DateTime, nullable=True)

    student = db.relationship("User", back_populates="borrow_records")
    book = db.relationship("Book", back_populates="borrow_records")


class Transaction(db.Model):
    __tablename__ = "transactions"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    book_id = db.Column(db.Integer, db.ForeignKey("books.id"), nullable=True)
    action = db.Column(
        db.String(50),
        nullable=False,
    )  # BORROW_REQUEST, BORROW_APPROVED, BORROW_REJECTED, RETURN_REQUEST, RETURN_APPROVED, RETURN_REJECTED
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    notes = db.Column(db.Text, nullable=True)


def create_default_admin(db_session, name: str = "Admin", email: str = "admin@edulibrary.com", password: str = "admin123"):
    """Create a default admin user if none exists."""
    from sqlalchemy import select

    existing_admin = db_session.execute(
        select(User).where(User.role == "admin")
    ).scalar_one_or_none()

    if existing_admin is None:
        admin = User(
            name=name,
            email=email,
            role="admin",
        )
        admin.set_password(password)
        db_session.add(admin)
        db_session.commit()


def seed_sample_books(db_session):
    """Populate the catalog with a few sample books if it's empty."""
    from sqlalchemy import select, func

    existing_count = db_session.execute(
        select(func.count(Book.id))
    ).scalar_one()

    if existing_count and existing_count > 0:
        return

    sample_books = [
        Book(
            title="Clean Code",
            author="Robert C. Martin",
            category="Software Engineering",
            total_copies=5,
            available_copies=5,
        ),
        Book(
            title="Introduction to Algorithms",
            author="Cormen, Leiserson, Rivest, Stein",
            category="Algorithms",
            total_copies=3,
            available_copies=3,
        ),
        Book(
            title="Design Patterns",
            author="Erich Gamma et al.",
            category="Software Design",
            total_copies=4,
            available_copies=4,
        ),
        Book(
            title="Database System Concepts",
            author="Silberschatz, Korth, Sudarshan",
            category="Databases",
            total_copies=2,
            available_copies=2,
        ),
        Book(
            title="Artificial Intelligence: A Modern Approach",
            author="Russell, Norvig",
            category="Artificial Intelligence",
            total_copies=2,
            available_copies=2,
        ),
    ]

    db_session.add_all(sample_books)
    db_session.commit()
