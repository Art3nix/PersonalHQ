"Forms for user authentication."

from flask_wtf import FlaskForm
from wtforms import StringField, PasswordField, BooleanField, SubmitField
from wtforms.validators import DataRequired, Email, EqualTo, Length

class LoginForm(FlaskForm):
    "Class representing the login form."
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired()])
    remember = BooleanField('Remember Me')
    submit = SubmitField('Log in')

class RegistrationForm(FlaskForm):
    "Class representing the registration form."
    first_name = StringField('First name', validators=[DataRequired(), Length(max=50)])
    last_name = StringField('Last name', validators=[DataRequired(), Length(max=50)])
    email = StringField('Email', validators=[DataRequired(), Email()])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField('Confirm password', validators=[DataRequired(), EqualTo('password')])
    tos_consent = BooleanField(
        'I agree to the Terms of Service and Privacy Policy',
        validators=[DataRequired(message="You must agree to the Terms and Privacy Policy to create an account.")]
    )
    submit = SubmitField('Create account')

class ForgotPasswordForm(FlaskForm):
    "Class representing the forgot password form."
    email = StringField('Email', validators=[DataRequired(), Email()])
    submit = SubmitField('Send the link')

class ResetPasswordForm(FlaskForm):
    "Class representing the reset password form."
    password = PasswordField('New password', validators=[DataRequired(), Length(min=8)])
    confirm_password = PasswordField('Confirm password', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Save the new password')

class LogoutForm(FlaskForm):
    "Class representing the logout button form."
