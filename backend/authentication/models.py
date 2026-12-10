from django.db import models
from django.contrib.auth.models import AbstractUser, BaseUserManager

class CustomUserManager(BaseUserManager):
    def create_user(self, username, email, password=None, **extra_fields):
        if not email:
            raise ValueError('The Email field must be set')
        email = self.normalize_email(email)
        user = self.model(username=username, email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, username, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)
        return self.create_user(username, email, password, **extra_fields)

class User(AbstractUser):
    email = models.EmailField(unique=True)
    phone_number = models.CharField(max_length=20, unique=True, null=True, blank=True)
    first_name = models.CharField(max_length=150)
    last_name = models.CharField(max_length=150)
    is_active = models.BooleanField(default=True)
    erp_user_id = models.CharField(max_length=80, unique=True, null=True, blank=True)
    source_system = models.CharField(max_length=50, default='MANUAL')
    is_synthetic = models.BooleanField(default=False, db_index=True)
    sync_status = models.CharField(max_length=20, default='LOCAL')
    source_updated_at = models.DateTimeField(null=True, blank=True)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = CustomUserManager()

    def __str__(self):
        return f"{self.username} ({self.email})"

    @property
    def role_names(self):
        if not hasattr(self, '_role_names'):
            self._role_names = set(self.user_roles.filter(status='ACTIVE').values_list('role__name', flat=True))
        return self._role_names

    @property
    def is_cod(self):
        return 'COD' in self.role_names

    @property
    def is_dean(self):
        return 'DEAN' in self.role_names

    @property
    def is_exam_officer(self):
        return 'EXAM_OFFICER' in self.role_names

    @property
    def is_lecturer(self):
        return hasattr(self, 'lecturer_profile')

    @property
    def has_invigilation_duties(self):
        if hasattr(self, 'lecturer_profile'):
            return self.lecturer_profile.duties.exists()
        return False

    @property
    def invigilation_duties_count(self):
        if hasattr(self, 'lecturer_profile'):
            return self.lecturer_profile.duties.count()
        return 0


class BrowserTabSession(models.Model):
    tab_id = models.CharField(max_length=64, primary_key=True)
    session_key = models.CharField(max_length=64, unique=True)
    updated_at = models.DateTimeField(auto_now=True)


class Role(models.Model):
    ADMIN = 'ADMIN'
    EXAM_OFFICER = 'EXAM_OFFICER'
    ACADEMIC_OFFICER = 'ACADEMIC_OFFICER'
    DEAN = 'DEAN'
    COD = 'COD'
    LECTURER = 'LECTURER'
    STUDENT = 'STUDENT'

    ROLE_CHOICES = [
        (ADMIN, 'System Administrator'),
        (EXAM_OFFICER, 'Examination Officer / Timetabler'),
        (ACADEMIC_OFFICER, 'Academic Officer'),
        (DEAN, 'Dean of School'),
        (COD, 'Chairman of Department'),
        (LECTURER, 'Lecturer'),
        (STUDENT, 'Student'),
    ]

    name = models.CharField(max_length=50, choices=ROLE_CHOICES, unique=True)
    description = models.TextField(blank=True, null=True)

    def __str__(self):
        return self.get_name_display()

class UserRole(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='user_roles')
    role = models.ForeignKey(Role, on_delete=models.CASCADE, related_name='role_users')
    is_synthetic = models.BooleanField(default=False, db_index=True)
    source_system = models.CharField(max_length=50, default='MANUAL')
    start_date = models.DateField(auto_now_add=True)
    end_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, default='ACTIVE')

    class Meta:
        unique_together = ('user', 'role')

    def __str__(self):
        return f"{self.user.username} - {self.role.name}"
