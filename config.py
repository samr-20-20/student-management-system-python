
import os


import os

class Config:
    SECRET_KEY = os.getenv(
        "SECRET_KEY",
        "development-secret-key-change-before-deployment"
    )

    DEBUG = True

    MYSQL_CONFIG = {
        "host": "localhost",
        "user": "root",
        "password": "Indore@1234",
        "database": "student_attendance_db",
        "port": 3306
    }

