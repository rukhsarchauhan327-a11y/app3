import os
import qrcode
import io
import base64
import csv
from datetime import datetime, date, timedelta
from flask import render_template, request, redirect, url_for, flash, session, jsonify, make_response
from flask_login import LoginManager, login_user, logout_user, login_required, current_user
from werkzeug.utils import secure_filename
from app import app, db
from models import User, Worker, AttendanceRecord, ClosureDay, PayrollRecord

# Initialize Flask-Login
login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# Authentication Routes
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']
        
        print(f"Login attempt: username={username}, password={password}")
        
        user = User.query.filter_by(username=username).first()
        print(f"User found: {user}")
        
        if user:
            print(f"User password hash: {user.password_hash}")
            password_check = user.check_password(password)
            print(f"Password check result: {password_check}")
            
            if password_check:
                login_user(user, remember=True)
                print(f"User logged in successfully: {user.username}")
                next_page = request.args.get('next')
                return redirect(next_page) if next_page else redirect(url_for('dashboard'))
            else:
                print("Password check failed")
                flash('Invalid username or password', 'error')
        else:
            print("User not found")
            flash('Invalid username or password', 'error')
    
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form['username']
        email = request.form['email']
        password = request.form['password']
        full_name = request.form['full_name']
        
        # Check if user already exists
        if User.query.filter_by(username=username).first():
            flash('Username already exists', 'error')
            return render_template('register.html')
        
        if User.query.filter_by(email=email).first():
            flash('Email already registered', 'error')
            return render_template('register.html')
        
        # Create new user
        user = User(
            username=username,
            email=email,
            full_name=full_name
        )
        user.set_password(password)
        
        db.session.add(user)
        db.session.commit()
        
        flash('Registration successful! Please login.', 'success')
        return redirect(url_for('login'))
    
    return render_template('register.html')

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('login'))

# Main Routes
@app.route('/')
@login_required
def dashboard():
    today = date.today()
    
    # Get statistics
    total_workers = Worker.query.filter_by(status='active').count()
    present_today = AttendanceRecord.query.filter_by(
        date=today,
        status='present'
    ).count()
    
    # Get recent attendance records
    recent_attendance = db.session.query(AttendanceRecord, Worker).join(
        Worker, AttendanceRecord.worker_id == Worker.id
    ).filter(AttendanceRecord.date == today).limit(10).all()
    
    # Get upcoming closure days
    upcoming_closures = ClosureDay.query.filter(
        ClosureDay.date >= today
    ).order_by(ClosureDay.date).limit(5).all()
    
    return render_template('dashboard.html',
                         total_workers=total_workers,
                         present_today=present_today,
                         attendance_percentage=round((present_today/total_workers*100) if total_workers > 0 else 0, 1),
                         recent_attendance=recent_attendance,
                         upcoming_closures=upcoming_closures)

@app.route('/workers')
@login_required
def workers():
    search = request.args.get('search', '')
    department = request.args.get('department', '')
    
    query = Worker.query.filter_by(status='active')
    
    if search:
        query = query.filter(
            db.or_(
                Worker.full_name.contains(search),
                Worker.worker_id.contains(search),
                Worker.phone.contains(search)
            )
        )
    
    if department:
        query = query.filter_by(department=department)
    
    workers_list = query.order_by(Worker.full_name).all()
    departments = db.session.query(Worker.department).distinct().all()
    
    return render_template('workers.html',
                         workers=workers_list,
                         departments=[d[0] for d in departments],
                         search=search,
                         selected_department=department)

@app.route('/worker/<int:worker_id>')
@login_required
def worker_profile(worker_id):
    worker = Worker.query.get_or_404(worker_id)
    
    # Get recent attendance
    recent_attendance = AttendanceRecord.query.filter_by(
        worker_id=worker_id
    ).order_by(AttendanceRecord.date.desc()).limit(30).all()
    
    # Calculate statistics
    this_month = date.today().replace(day=1)
    month_attendance = AttendanceRecord.query.filter(
        AttendanceRecord.worker_id == worker_id,
        AttendanceRecord.date >= this_month,
        AttendanceRecord.status == 'present'
    ).count()
    
    return render_template('worker_profile.html',
                         worker=worker,
                         recent_attendance=recent_attendance,
                         month_attendance=month_attendance)

def generate_worker_id(department):
    """Generate unique worker ID based on department"""
    dept_prefix = department[:2].upper()
    
    # Get the highest existing ID for this department
    existing = Worker.query.filter(
        Worker.worker_id.like(f'{dept_prefix}%')
    ).order_by(Worker.worker_id.desc()).first()
    
    if existing:
        try:
            last_num = int(existing.worker_id[2:])
            new_num = last_num + 1
        except:
            new_num = 1
    else:
        new_num = 1
    
    return f"{dept_prefix}{new_num:03d}"

def generate_qr_code(worker_id):
    """Generate QR code for worker"""
    qr = qrcode.QRCode(version=1, box_size=10, border=5)
    qr.add_data(f"SMARTWORKER:{worker_id}")
    qr.make(fit=True)
    
    img = qr.make_image(fill_color="black", back_color="white")
    
    # Convert to base64 string
    buffered = io.BytesIO()
    img.save(buffered, format="PNG")
    img_str = base64.b64encode(buffered.getvalue()).decode()
    
    return f"data:image/png;base64,{img_str}"

@app.route('/add_worker', methods=['GET', 'POST'])
@login_required
def add_worker():
    if request.method == 'POST':
        # Generate worker ID
        worker_id = generate_worker_id(request.form['department'])
        
        # Create new worker
        worker = Worker(
            worker_id=worker_id,
            full_name=request.form['full_name'],
            phone=request.form['phone'],
            email=request.form.get('email'),
            address=request.form.get('address'),
            position=request.form['position'],
            department=request.form['department'],
            employee_type=request.form['employee_type'],
            join_date=datetime.strptime(request.form['join_date'], '%Y-%m-%d').date(),
            pay_type=request.form['pay_type']
        )
        
        # Set payment details based on pay type
        if worker.pay_type == 'daily':
            worker.daily_rate = float(request.form.get('daily_rate', 0))
            if request.form.get('start_time'):
                worker.start_time = datetime.strptime(request.form.get('start_time'), '%H:%M').time()
            if request.form.get('end_time'):
                worker.end_time = datetime.strptime(request.form.get('end_time'), '%H:%M').time()
            worker.break_duration = int(request.form.get('break_duration', 60))
        elif worker.pay_type == 'monthly':
            worker.monthly_salary = float(request.form.get('monthly_salary', 0))
            worker.allowed_leaves_per_month = int(request.form.get('allowed_leaves', 2))
            if request.form.get('leave_deduction'):
                worker.leave_deduction_per_day = float(request.form.get('leave_deduction'))
            worker.leave_policy_enabled = 'leave_policy_enabled' in request.form
        elif worker.pay_type == 'hourly':
            worker.hourly_rate = float(request.form.get('hourly_rate', 0))
        
        # Overtime settings
        worker.overtime_enabled = 'overtime_enabled' in request.form
        if worker.overtime_enabled and request.form.get('overtime_rate'):
            worker.overtime_rate = float(request.form.get('overtime_rate'))
            worker.overtime_type = request.form.get('overtime_type', 'hour')
        
        # Generate QR code
        worker.qr_code = generate_qr_code(worker_id)
        
        db.session.add(worker)
        db.session.commit()
        
        flash(f'Worker {worker.full_name} added successfully with ID: {worker_id}', 'success')
        return redirect(url_for('workers'))
    
    return render_template('edit_worker.html', worker=None)

@app.route('/edit_worker/<int:worker_id>', methods=['GET', 'POST'])
@login_required
def edit_worker(worker_id):
    worker = Worker.query.get_or_404(worker_id)
    
    if request.method == 'POST':
        # Update worker details
        worker.full_name = request.form['full_name']
        worker.phone = request.form['phone']
        worker.email = request.form.get('email')
        worker.address = request.form.get('address')
        worker.position = request.form['position']
        worker.department = request.form['department']
        worker.employee_type = request.form['employee_type']
        worker.join_date = datetime.strptime(request.form['join_date'], '%Y-%m-%d').date()
        worker.pay_type = request.form['pay_type']
        
        # Update payment details based on pay type
        if worker.pay_type == 'daily':
            worker.daily_rate = float(request.form.get('daily_rate', 0))
            if request.form.get('start_time'):
                worker.start_time = datetime.strptime(request.form.get('start_time'), '%H:%M').time()
            if request.form.get('end_time'):
                worker.end_time = datetime.strptime(request.form.get('end_time'), '%H:%M').time()
            worker.break_duration = int(request.form.get('break_duration', 60))
        elif worker.pay_type == 'monthly':
            worker.monthly_salary = float(request.form.get('monthly_salary', 0))
            worker.allowed_leaves_per_month = int(request.form.get('allowed_leaves', 2))
            if request.form.get('leave_deduction'):
                worker.leave_deduction_per_day = float(request.form.get('leave_deduction'))
            worker.leave_policy_enabled = 'leave_policy_enabled' in request.form
        elif worker.pay_type == 'hourly':
            worker.hourly_rate = float(request.form.get('hourly_rate', 0))
        
        # Overtime settings
        worker.overtime_enabled = 'overtime_enabled' in request.form
        if worker.overtime_enabled and request.form.get('overtime_rate'):
            worker.overtime_rate = float(request.form.get('overtime_rate'))
            worker.overtime_type = request.form.get('overtime_type', 'hour')
        
        worker.updated_at = datetime.utcnow()
        
        db.session.commit()
        flash(f'Worker {worker.full_name} updated successfully', 'success')
        return redirect(url_for('worker_profile', worker_id=worker_id))
    
    template_name = 'edit_daily_worker.html' if worker.pay_type == 'daily' else 'edit_worker.html'
    return render_template(template_name, worker=worker)

@app.route('/attendance')
@login_required
def attendance():
    selected_date = request.args.get('date', date.today().isoformat())
    selected_date = datetime.strptime(selected_date, '%Y-%m-%d').date()
    
    # Get all workers and their attendance for the selected date
    workers = Worker.query.filter_by(status='active').all()
    attendance_data = []
    
    for worker in workers:
        attendance = AttendanceRecord.query.filter_by(
            worker_id=worker.id,
            date=selected_date
        ).first()
        
        attendance_data.append({
            'worker': worker,
            'attendance': attendance
        })
    
    # Check if it's a closure day
    closure = ClosureDay.query.filter_by(date=selected_date).first()
    
    return render_template('attendance.html',
                         attendance_data=attendance_data,
                         selected_date=selected_date,
                         closure=closure,
                         timedelta=timedelta)

@app.route('/worker_attendance/<int:worker_id>')
@login_required
def worker_attendance(worker_id):
    worker = Worker.query.get_or_404(worker_id)
    
    # Get month and year from query params
    month = int(request.args.get('month', date.today().month))
    year = int(request.args.get('year', date.today().year))
    
    # Get attendance records for the month
    start_date = date(year, month, 1)
    if month == 12:
        end_date = date(year + 1, 1, 1) - timedelta(days=1)
    else:
        end_date = date(year, month + 1, 1) - timedelta(days=1)
    
    attendance_records = AttendanceRecord.query.filter(
        AttendanceRecord.worker_id == worker_id,
        AttendanceRecord.date >= start_date,
        AttendanceRecord.date <= end_date
    ).order_by(AttendanceRecord.date).all()
    
    # Create calendar data
    calendar_data = {}
    for record in attendance_records:
        calendar_data[record.date.day] = record
    
    return render_template('worker_attendance.html',
                         worker=worker,
                         calendar_data=calendar_data,
                         month=month,
                         year=year,
                         start_date=start_date,
                         end_date=end_date,
                         timedelta=timedelta,
                         date=date)

@app.route('/id_card/<int:worker_id>', methods=['GET', 'POST'])
@login_required
def id_card(worker_id):
    worker = Worker.query.get_or_404(worker_id)
    
    if request.method == 'POST':
        if 'regenerate_qr' in request.form:
            # Generate new QR code
            worker.qr_code = generate_qr_code(worker.worker_id)
            worker.updated_at = datetime.utcnow()
            db.session.commit()
            flash('New QR code generated successfully', 'success')
            return redirect(url_for('id_card', worker_id=worker_id))
    
    # Generate QR code if not exists
    if not worker.qr_code:
        worker.qr_code = generate_qr_code(worker.worker_id)
        db.session.commit()
    
    return render_template('id_card.html', worker=worker, date=date, timedelta=timedelta)

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    if request.method == 'POST':
        action = request.form.get('action')
        
        if action == 'update_profile':
            current_user.full_name = request.form['full_name']
            current_user.email = request.form['email']
            db.session.commit()
            flash('Profile updated successfully', 'success')
            
        elif action == 'change_password':
            current_password = request.form['current_password']
            new_password = request.form['new_password']
            confirm_password = request.form['confirm_password']
            
            if not current_user.check_password(current_password):
                flash('Current password is incorrect', 'error')
            elif new_password != confirm_password:
                flash('New passwords do not match', 'error')
            elif len(new_password) < 6:
                flash('Password must be at least 6 characters long', 'error')
            else:
                current_user.set_password(new_password)
                db.session.commit()
                flash('Password changed successfully', 'success')
        
        return redirect(url_for('profile'))
    
    return render_template('profile.html', Worker=Worker, AttendanceRecord=AttendanceRecord, date=date)

@app.route('/mark_attendance', methods=['POST'])
@login_required
def mark_attendance():
    if 'bulk_action' in request.form:
        # Bulk attendance marking
        attendance_date = datetime.strptime(request.form['date'], '%Y-%m-%d').date()
        status = request.form['status']
        
        workers = Worker.query.filter_by(status='active').all()
        for worker in workers:
            existing = AttendanceRecord.query.filter_by(
                worker_id=worker.id,
                date=attendance_date
            ).first()
            
            if existing:
                existing.status = status
                if status == 'present':
                    existing.check_in_time = datetime.now()
                else:
                    existing.check_in_time = None
                    existing.check_out_time = None
            else:
                attendance = AttendanceRecord(
                    worker_id=worker.id,
                    date=attendance_date,
                    status=status,
                    check_in_time=datetime.now() if status == 'present' else None
                )
                db.session.add(attendance)
        
        db.session.commit()
        flash(f'Bulk attendance marked as {status} for all workers', 'success')
    else:
        # Individual attendance marking
        worker_id = request.form['worker_id']
        attendance_date = datetime.strptime(request.form['date'], '%Y-%m-%d').date()
        status = request.form['status']
        
        # Check if attendance already exists
        existing = AttendanceRecord.query.filter_by(
            worker_id=worker_id,
            date=attendance_date
        ).first()
        
        if existing:
            existing.status = status
            if status == 'present':
                if not existing.check_in_time:
                    existing.check_in_time = datetime.now()
            else:
                existing.check_in_time = None
                existing.check_out_time = None
        else:
            attendance = AttendanceRecord(
                worker_id=worker_id,
                date=attendance_date,
                status=status,
                check_in_time=datetime.now() if status == 'present' else None
            )
            db.session.add(attendance)
        
        db.session.commit()
        flash('Attendance marked successfully', 'success')
    
    return redirect(url_for('attendance', date=request.form['date']))

@app.route('/export_data')
@login_required
def export_data():
    # Create CSV response
    output = io.StringIO()
    writer = csv.writer(output)
    
    # Write header
    writer.writerow([
        'Worker ID', 'Full Name', 'Department', 'Position', 'Phone', 'Email',
        'Employee Type', 'Join Date', 'Pay Type', 'Daily Rate', 'Monthly Salary',
        'Status', 'Date', 'Attendance Status', 'Check In', 'Check Out'
    ])
    
    # Write worker and attendance data
    workers = Worker.query.all()
    for worker in workers:
        for attendance in worker.attendance_records:
            writer.writerow([
                worker.worker_id,
                worker.full_name,
                worker.department,
                worker.position,
                worker.phone,
                worker.email or '',
                worker.employee_type,
                worker.join_date.strftime('%Y-%m-%d'),
                worker.pay_type,
                worker.daily_rate or '',
                worker.monthly_salary or '',
                worker.status,
                attendance.date.strftime('%Y-%m-%d'),
                attendance.status,
                attendance.check_in_time.strftime('%H:%M') if attendance.check_in_time else '',
                attendance.check_out_time.strftime('%H:%M') if attendance.check_out_time else ''
            ])
    
    # Create response
    response = make_response(output.getvalue())
    response.headers['Content-Type'] = 'text/csv'
    response.headers['Content-Disposition'] = f'attachment; filename=smartworker_data_{date.today().isoformat()}.csv'
    
    return response


