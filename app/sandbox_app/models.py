import uuid
from datetime import datetime
from sandbox_app import db


class JobGroup(db.Model):
    __tablename__ = 'job_groups'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    target_url = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    status = db.Column(db.String(20), default='pending')
    jobs = db.relationship('SandboxJob', back_populates='group', lazy='joined')

    def to_dict(self):
        return {
            'id': self.id,
            'target_url': self.target_url,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'status': self.status,
            'sandboxes': {
                job.sandbox_type: job.to_dict() for job in self.jobs
            }
        }


class SandboxJob(db.Model):
    __tablename__ = 'sandbox_jobs'

    id = db.Column(db.String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    group_id = db.Column(db.String(36), db.ForeignKey('job_groups.id'), nullable=False)
    sandbox_type = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), default='pending')
    celery_task_id = db.Column(db.String(255))
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)
    result_dir = db.Column(db.Text)
    screenshot_path = db.Column(db.Text)
    bats_output = db.Column(db.Text)
    bats_passed = db.Column(db.Integer)
    bats_failed = db.Column(db.Integer)
    error_message = db.Column(db.Text)
    log_output = db.Column(db.Text)
    renderer_type = db.Column(db.String(20), default='playwright')
    group = db.relationship('JobGroup', back_populates='jobs')

    def to_dict(self):
        d = {
            'id': self.id,
            'sandbox_type': self.sandbox_type,
            'status': self.status,
            'started_at': self.started_at.isoformat() if self.started_at else None,
            'finished_at': self.finished_at.isoformat() if self.finished_at else None,
            'bats_output': self.bats_output,
            'bats_passed': self.bats_passed,
            'bats_failed': self.bats_failed,
            'error_message': self.error_message,
            'log_output': self.log_output,
            'renderer_type': self.renderer_type,
            'screenshot_url': None,
        }
        if self.screenshot_path:
            d['screenshot_url'] = '/data/' + self.screenshot_path
        return d
