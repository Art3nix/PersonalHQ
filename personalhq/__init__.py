"""Application factory for Personal HQ."""

import os
import time
from datetime import timedelta
from flask import Flask, render_template, session, request
from flask_login import current_user
from flask_compress import Compress
from werkzeug.middleware.proxy_fix import ProxyFix
from personalhq.services.time_service import get_local_now, get_logical_today
from personalhq.extensions import db, bcrypt, login_manager, migrate, csrf, mail, limiter
from personalhq import models
from personalhq.demo import configure_demo, create_demo_tables, mount_demo
from personalhq.services.today_service import note_visit

from config.development import DevelopmentConfig
from config.production import ProductionConfig
from config.testing import DockerTestingConfig, LocalTestingConfig

CONFIG_MAP = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "docker_testing": DockerTestingConfig,
    "local_testing": LocalTestingConfig
}

def create_app(config_name=None, is_demo=False):
    """Creates and configures the Flask application. is_demo builds the public demo, see demo.py."""
    app = Flask(__name__)

    if config_name is None:
        config_name = os.environ.get("FLASK_CONFIG", "development")

    app.config.from_object(CONFIG_MAP.get(config_name, DevelopmentConfig))
    if is_demo:
        configure_demo(app)

    Compress(app)

    db.init_app(app)
    migrate.init_app(app, db)
    bcrypt.init_app(app)
    login_manager.login_view = 'auth.login'
    login_manager.init_app(app)
    csrf.init_app(app)
    mail.init_app(app)
    if not is_demo:
        limiter.init_app(app)  # The demo has its own limits

    @login_manager.user_loader
    def load_user(user_id):
        return models.User.query.get(int(user_id))

    # Global error handlers
    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def server_error(error):
        db.session.rollback()
        return render_template('errors/500.html'), 500

    @app.errorhandler(429)
    def ratelimit_handler(e):
        return render_template('errors/429.html', description="You have exceeded your request limit. Please try again in a few minutes."), 429

    # Register Blueprints
    from personalhq.routes.landing import landing_bp
    app.register_blueprint(landing_bp)
    from personalhq.routes.dashboard import dashboard_bp
    app.register_blueprint(dashboard_bp)
    from personalhq.routes.capture import capture_bp
    app.register_blueprint(capture_bp)
    from personalhq.routes.auth import auth_bp
    app.register_blueprint(auth_bp)
    from personalhq.routes.billing import billing_bp
    app.register_blueprint(billing_bp)
    from personalhq.routes.habits import habits_api_bp, habits_view_bp
    app.register_blueprint(habits_api_bp)
    app.register_blueprint(habits_view_bp)
    from personalhq.routes.braindumps import braindumps_api_bp, braindumps_view_bp
    app.register_blueprint(braindumps_api_bp)
    app.register_blueprint(braindumps_view_bp)
    from personalhq.routes.time_buckets import time_buckets_api_bp, time_buckets_view_bp
    app.register_blueprint(time_buckets_api_bp)
    app.register_blueprint(time_buckets_view_bp)
    from personalhq.routes.focus_sessions import focus_api_bp, focus_view_bp
    app.register_blueprint(focus_api_bp)
    app.register_blueprint(focus_view_bp)
    from personalhq.routes.identities import identities_api_bp, identities_view_bp
    app.register_blueprint(identities_api_bp)
    app.register_blueprint(identities_view_bp)
    from personalhq.routes.journals import journals_view_bp, journals_api_bp
    app.register_blueprint(journals_view_bp)
    app.register_blueprint(journals_api_bp)
    from personalhq.routes.settings import settings_bp
    app.register_blueprint(settings_bp)


    @app.route('/health')
    def health():
        from flask import jsonify
        return jsonify({"status": "ok"}), 200

    @app.url_defaults
    def version_static_files(endpoint, values):
        """Adds ?v= to static links, because browsers keep those files for a year."""
        if endpoint == 'static' and values.get('filename'):
            try:
                path = os.path.join(app.static_folder, values['filename'])
                values['v'] = int(os.path.getmtime(path))
            except OSError:
                pass

    @app.context_processor
    def inject_global_template_variables():
        """Injects variables into ALL templates automatically."""
        if current_user.is_authenticated:
            # 1. Temporarily clear override to find the true mathematical base day
            temp_override = getattr(current_user, 'day_closed_on', None)
            current_user.day_closed_on = None
            true_base = get_logical_today(current_user)
            current_user.day_closed_on = temp_override

            # 2. Calculate the states
            now = get_local_now()
            is_overtime = now.date() > true_base
            is_day_closed_early = (temp_override == true_base)

            # 3. Determine the final "Today" to display in the UI
            display_today = true_base + timedelta(days=1) if is_day_closed_early else true_base

            return {
                'is_overtime': is_overtime,
                'is_day_closed_early': is_day_closed_early,
                'today': display_today 
            }

        return {
            'is_overtime': False,
            'is_day_closed_early': False,
            'today': None
        }

    @app.before_request
    def track_user_activity():
        """Logs passive page views to help calculate the user's sleep window."""
        # Skip static files to save resources
        if request.endpoint and 'static' in request.endpoint:
            return

        if current_user.is_authenticated:
            now = time.time()
            last_logged = session.get('last_activity_log', 0)

            # Only write to the database if 15 minutes (900 seconds) have passed
            if (now - last_logged) > 900:
                new_log = models.user_activity.UserActivity(user_id=current_user.id)
                db.session.add(new_log)
                db.session.commit()

                # Update the session with the new timestamp
                session['last_activity_log'] = now

            if note_visit(current_user):
                db.session.commit()

    @app.after_request
    def add_header(response):
        """Cache static files for 1 year to improve performance/TTFB."""
        if 'static' in request.path:
            response.cache_control.max_age = 31536000
            response.cache_control.public = True
        return response

    if is_demo:
        create_demo_tables(app)
    else:
        mount_demo(app, lambda: create_app(config_name, is_demo=True))
        # Trust the reverse proxy headers from Nginx
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    return app
