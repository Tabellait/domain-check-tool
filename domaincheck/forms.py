from flask_wtf import FlaskForm
from wtforms import BooleanField, IntegerField, PasswordField, StringField, SubmitField, TextAreaField
from flask_wtf.file import FileField, FileAllowed, FileRequired
from wtforms.validators import DataRequired, InputRequired, Length, NumberRange, Optional


class AddDomainForm(FlaskForm):
    domain = StringField("Domain", validators=[DataRequired(), Length(min=1, max=253)])


class ManualCheckForm(FlaskForm):
    domain = StringField("Domain", validators=[DataRequired(), Length(min=1, max=253)])


class ImportDomainsForm(FlaskForm):
    file = FileField(
        "File",
        validators=[
            FileRequired(),
            FileAllowed(["txt"], "Upload a .txt file"),
        ],
    )
    submit = SubmitField("Import")


class LoginForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=1, max=64)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=1, max=128)])


class AdminCreateUserForm(FlaskForm):
    username = StringField("Username", validators=[DataRequired(), Length(min=3, max=64)])
    password = PasswordField("Password", validators=[DataRequired(), Length(min=8, max=128)])
    is_admin = BooleanField("Admin", default=False)


class AdminSettingsForm(FlaskForm):
    smtp_host = StringField("SMTP Host", validators=[Optional(), Length(max=255)])
    smtp_port = IntegerField("SMTP Port", validators=[Optional(), NumberRange(min=1, max=65535)])
    smtp_username = StringField("SMTP Username", validators=[Optional(), Length(max=255)])
    smtp_password = PasswordField("SMTP Password", validators=[Optional(), Length(max=255)])
    smtp_use_starttls = BooleanField("Use STARTTLS", default=True)
    smtp_use_ssl = BooleanField("Use SSL", default=False)
    smtp_from_email = StringField("From Email", validators=[Optional(), Length(max=255)])
    notify_to_emails = TextAreaField(
        "Notify To (comma-separated)",
        validators=[Optional(), Length(max=2000)],
    )

    slack_enabled = BooleanField("Enable Slack notifications", default=False)
    slack_webhook_url = PasswordField(
        "Slack Webhook URL",
        validators=[Optional(), Length(max=2000)],
    )

    virustotal_api_key = PasswordField(
        "VirusTotal API Key",
        validators=[Optional(), Length(max=255)],
    )


class ScheduleForm(FlaskForm):
    schedule_enabled = BooleanField("Enable scheduled checks")
    schedule_interval_minutes = IntegerField(
        "Interval (minutes)", validators=[InputRequired(), NumberRange(min=5, max=1440)]
    )
    submit = SubmitField("Save")


class AdminActionForm(FlaskForm):
    submit = SubmitField("Run")
