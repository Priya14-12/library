from __future__ import annotations

import os
from datetime import datetime, timedelta

from flask import (
    Flask,
    render_template,
    request,
    redirect,
    url_for,
    session,
    flash,
)
from werkzeug.security import generate_password_hash, check_password_hash

from database import db
from models import User, Book, BorrowRecord, Transaction, create_default_admin, seed_sample_books


BASE_DIR = os.path.abspath(os.path.dirname(__file__))
DB_PATH = os.path.join(BASE_DIR, "library.db")


def create_app() -> Flask:
    app = Flask(__name__)
    app.config["SECRET_KEY"] = os.getenv("SECRET_KEY", "dev-secret-key-change-me")
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{DB_PATH}"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

    db.init_app(app)

    with app.app_context():
        db.create_all()
        create_default_admin(db.session)
        seed_sample_books(db.session)

    # ---------------------
    # Helper functions
    # ---------------------

    def current_user() -> User | None:
        user_id = session.get("user_id")
        if not user_id:
            return None
        return User.query.get(user_id)

    def login_required(role: str | None = None):
        def decorator(fn):
            from functools import wraps

            @wraps(fn)
            def wrapper(*args, **kwargs):
                user = current_user()
                if not user:
                    flash("Please log in to continue.", "warning")
                    return redirect(url_for("index"))
                if role and user.role != role:
                    flash("You are not authorized to access this section.", "danger")
                    return redirect(url_for("index"))
                return fn(*args, **kwargs)

            return wrapper

        return decorator

    # ---------------------
    # Public routes
    # ---------------------

    @app.route("/")
    def index():
        user = current_user()
        if user:
            if user.role == "student":
                return redirect(url_for("student_dashboard"))
            if user.role == "librarian":
                return redirect(url_for("librarian_dashboard"))
            if user.role == "admin":
                return redirect(url_for("admin_dashboard"))
        return render_template("index.html")

    @app.post("/register")
    def register():
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        roll_number = request.form.get("roll_number", "").strip()

        if not all([name, email, password, roll_number]):
            flash("All fields are required.", "danger")
            return redirect(url_for("index"))

        existing = User.query.filter_by(email=email).first()
        if existing:
            flash("Email is already registered.", "danger")
            return redirect(url_for("index"))

        user = User(
            name=name,
            email=email,
            roll_number=roll_number,
            role="student",
        )
        user.set_password(password)
        db.session.add(user)
        db.session.commit()

        flash("Registration successful! Please log in.", "success")
        return redirect(url_for("index"))

    @app.post("/login")
    def login():
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        role = request.form.get("role", "student")

        user = User.query.filter_by(email=email, role=role).first()
        if not user or not user.check_password(password):
            flash("Invalid credentials.", "danger")
            return redirect(url_for("index"))

        session["user_id"] = user.id
        session["role"] = user.role

        if user.role == "student":
            return redirect(url_for("student_dashboard"))
        if user.role == "librarian":
            return redirect(url_for("librarian_dashboard"))
        if user.role == "admin":
            return redirect(url_for("admin_dashboard"))
        return redirect(url_for("index"))

    @app.get("/logout")
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("index"))

    # ---------------------
    # Student routes
    # ---------------------

    @app.get("/student/dashboard")
    @login_required("student")
    def student_dashboard():
        user = current_user()
        query = request.args.get("q", "").strip()
        category = request.args.get("category", "").strip()

        books_query = Book.query
        if query:
            books_query = books_query.filter(
                db.or_(
                    Book.title.ilike(f"%{query}%"),
                    Book.author.ilike(f"%{query}%"),
                )
            )
        if category:
            books_query = books_query.filter(Book.category.ilike(f"%{category}%"))

        books = books_query.order_by(Book.title.asc()).all()
        borrowed = (
            BorrowRecord.query.filter_by(student_id=user.id)
            .order_by(BorrowRecord.requested_at.desc())
            .all()
        )

        return render_template(
            "student_dashboard.html",
            user=user,
            books=books,
            borrowed=borrowed,
            search_query=query,
            search_category=category,
        )

    @app.post("/student/request_borrow/<int:book_id>")
    @login_required("student")
    def request_borrow(book_id: int):
        user = current_user()
        book = Book.query.get_or_404(book_id)

        if book.available_copies <= 0:
            flash("Book is not currently available.", "warning")
            return redirect(url_for("student_dashboard"))

        record = BorrowRecord(
            student_id=user.id,
            book_id=book.id,
            status="PENDING",
        )
        db.session.add(record)
        db.session.add(
            Transaction(
                user_id=user.id,
                book_id=book.id,
                action="BORROW_REQUEST",
                notes=f"Borrow request for '{book.title}'",
            )
        )
        db.session.commit()

        flash("Borrow request submitted.", "success")
        return redirect(url_for("student_dashboard"))

    @app.post("/student/request_return/<int:record_id>")
    @login_required("student")
    def request_return(record_id: int):
        user = current_user()
        record = BorrowRecord.query.get_or_404(record_id)

        if record.student_id != user.id or record.status != "BORROWED":
            flash("You cannot return this book.", "danger")
            return redirect(url_for("student_dashboard"))

        record.status = "RETURN_REQUEST"
        db.session.add(
            Transaction(
                user_id=user.id,
                book_id=record.book_id,
                action="RETURN_REQUEST",
                notes="Return requested by student",
            )
        )
        db.session.commit()

        flash("Return request sent to librarian.", "info")
        return redirect(url_for("student_dashboard"))

    # ---------------------
    # Librarian routes
    # ---------------------

    @app.get("/librarian/dashboard")
    @login_required("librarian")
    def librarian_dashboard():
        user = current_user()
        books = Book.query.order_by(Book.title.asc()).all()

        borrow_requests = (
            BorrowRecord.query.filter(BorrowRecord.status.in_(["PENDING", "RETURN_REQUEST"]))
            .order_by(BorrowRecord.requested_at.asc())
            .all()
        )

        return render_template(
            "librarian_dashboard.html",
            user=user,
            books=books,
            borrow_requests=borrow_requests,
        )

    @app.post("/librarian/books")
    @login_required("librarian")
    def add_book():
        title = request.form.get("title", "").strip()
        author = request.form.get("author", "").strip()
        category = request.form.get("category", "").strip()
        total_copies = int(request.form.get("total_copies", 1))

        if not all([title, author, category]):
            flash("All book fields are required.", "danger")
            return redirect(url_for("librarian_dashboard"))

        book = Book(
            title=title,
            author=author,
            category=category,
            total_copies=total_copies,
            available_copies=total_copies,
        )
        db.session.add(book)
        db.session.commit()

        flash("Book added successfully.", "success")
        return redirect(url_for("librarian_dashboard"))

    @app.post("/librarian/books/<int:book_id>/update")
    @login_required("librarian")
    def update_book(book_id: int):
        book = Book.query.get_or_404(book_id)
        title = request.form.get("title", "").strip()
        author = request.form.get("author", "").strip()
        category = request.form.get("category", "").strip()
        total_copies = int(request.form.get("total_copies", book.total_copies))

        if not all([title, author, category]):
            flash("All book fields are required.", "danger")
            return redirect(url_for("librarian_dashboard"))

        diff = total_copies - book.total_copies
        book.title = title
        book.author = author
        book.category = category
        book.total_copies = total_copies
        book.available_copies = max(0, book.available_copies + diff)

        db.session.commit()

        flash("Book updated successfully.", "success")
        return redirect(url_for("librarian_dashboard"))

    @app.post("/librarian/requests/<int:record_id>/approve")
    @login_required("librarian")
    def approve_request(record_id: int):
        librarian = current_user()
        record = BorrowRecord.query.get_or_404(record_id)
        book = record.book

        if record.status == "PENDING":
            if book.available_copies <= 0:
                flash("No copies available to approve this request.", "warning")
                return redirect(url_for("librarian_dashboard"))

            book.available_copies -= 1
            record.status = "BORROWED"
            record.approved_at = datetime.utcnow()
            record.due_date = datetime.utcnow() + timedelta(days=14)
            action = "BORROW_APPROVED"
        elif record.status == "RETURN_REQUEST":
            book.available_copies += 1
            record.status = "RETURNED"
            record.returned_at = datetime.utcnow()
            action = "RETURN_APPROVED"
        else:
            flash("Request cannot be approved.", "danger")
            return redirect(url_for("librarian_dashboard"))

        db.session.add(
            Transaction(
                user_id=librarian.id,
                book_id=book.id,
                action=action,
                notes=f"Request {record.id} processed by librarian",
            )
        )
        db.session.commit()

        flash("Request processed successfully.", "success")
        return redirect(url_for("librarian_dashboard"))

    @app.post("/librarian/requests/<int:record_id>/reject")
    @login_required("librarian")
    def reject_request(record_id: int):
        librarian = current_user()
        record = BorrowRecord.query.get_or_404(record_id)

        if record.status not in ("PENDING", "RETURN_REQUEST"):
            flash("Request cannot be rejected.", "danger")
            return redirect(url_for("librarian_dashboard"))

        action = (
            "BORROW_REJECTED" if record.status == "PENDING" else "RETURN_REJECTED"
        )
        record.status = action

        db.session.add(
            Transaction(
                user_id=librarian.id,
                book_id=record.book_id,
                action=action,
                notes=f"Request {record.id} rejected by librarian",
            )
        )
        db.session.commit()

        flash("Request rejected.", "info")
        return redirect(url_for("librarian_dashboard"))

    # ---------------------
    # Admin routes
    # ---------------------

    @app.get("/admin/dashboard")
    @login_required("admin")
    def admin_dashboard():
        user = current_user()
        students = User.query.filter_by(role="student").all()
        librarians = User.query.filter_by(role="librarian").all()
        transactions = Transaction.query.order_by(Transaction.timestamp.desc()).limit(100).all()

        return render_template(
            "admin_dashboard.html",
            user=user,
            students=students,
            librarians=librarians,
            transactions=transactions,
        )

    @app.post("/admin/create_librarian")
    @login_required("admin")
    def create_librarian():
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not all([name, email, password]):
            flash("All fields are required.", "danger")
            return redirect(url_for("admin_dashboard"))

        existing = User.query.filter_by(email=email).first()
        if existing:
            flash("Email already in use.", "danger")
            return redirect(url_for("admin_dashboard"))

        librarian = User(
            name=name,
            email=email,
            role="librarian",
        )
        librarian.set_password(password)
        db.session.add(librarian)
        db.session.commit()

        flash("Librarian created successfully.", "success")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/deactivate_user/<int:user_id>")
    @login_required("admin")
    def deactivate_user(user_id: int):
        target = User.query.get_or_404(user_id)
        target.is_active = False
        db.session.commit()
        flash("User deactivated.", "info")
        return redirect(url_for("admin_dashboard"))

    @app.post("/admin/activate_user/<int:user_id>")
    @login_required("admin")
    def activate_user(user_id: int):
        target = User.query.get_or_404(user_id)
        target.is_active = True
        db.session.commit()
        flash("User activated.", "success")
        return redirect(url_for("admin_dashboard"))

    return app


if __name__ == "__main__":
    app = create_app()
    app.run(debug=True)
