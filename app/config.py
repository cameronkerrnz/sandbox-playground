import os


class Config:
    SQLALCHEMY_DATABASE_URI = os.environ.get(
        'DATABASE_URL',
        'postgresql://sandbox:S4ndb0x_Secr3t!@127.0.0.1/sandbox_app'
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    CELERY_BROKER_URL = os.environ.get('REDIS_URL', 'redis://127.0.0.1:6379/0')
    CELERY_RESULT_BACKEND = os.environ.get('REDIS_URL', 'redis://127.0.0.1:6379/0')
    HOST_IP = os.environ.get('HOST_IP', '192.168.56.10')
    DATA_DIR = os.environ.get('DATA_DIR', '/data')
    APP_DIR = os.environ.get('APP_DIR', '/var/www/sandbox_app')
