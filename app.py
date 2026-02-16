# AGREGAMOS render_template AQUI
from flask import Flask, render_template 
from routes.main import main_bp
from routes.admin import admin_bp
import os
from routes.reportes import reportes_bp
from flask_wtf.csrf import CSRFProtect
from datetime import timedelta

app = Flask(__name__)
app.secret_key = 'supersecreto'

csrf = CSRFProtect(app)

# --- CONFIGURACIÓN DE SEGURIDAD DE SESIÓN ---
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(minutes=20) # Cierra sesión tras 20 mins
app.config['SESSION_COOKIE_SECURE'] = False # Pon True si usas HTTPS (recomendado en producción)
app.config['SESSION_COOKIE_HTTPONLY'] = True # Evita que JavaScript lea la cookie (anti-XSS)

# ==============================================================
#  SEGURIDAD ANTI-CACHÉ (ESTO ARREGLA EL BOTÓN ATRÁS)
# ==============================================================
@app.after_request
def add_header(response):
    """
    Agrega cabeceras HTTP a cada respuesta para decirle al navegador
    que NO guarde la página en memoria ni en disco.
    """
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response
# ==============================================================

# Manejador para error 404 (Página no encontrada)
@app.errorhandler(404)
def page_not_found(e):
    return render_template('errores.html', codigo=404, mensaje="Página no encontrada"), 404

# Manejador para error 500 (Error interno del servidor)
@app.errorhandler(500)
def internal_server_error(e):
    # Aquí podrías guardar el error real en un log interno
    return render_template('errores.html', codigo=500, mensaje="Error interno del sistema"), 500

# Manejador para error 403 (Acceso Prohibido - Útil para tu admin_required)
@app.errorhandler(403)
def access_forbidden(e):
    return render_template('errores.html', codigo=403, mensaje="Acceso denegado / Prohibido"), 403

# Configuración Carpeta Uploads
UPLOAD_FOLDER = 'uploads'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER

# REGISTRO DE BLUEPRINTS (Las rutas separadas)
app.register_blueprint(main_bp)
app.register_blueprint(admin_bp, url_prefix='/admin')
app.register_blueprint(reportes_bp, url_prefix='/reportes')

if __name__ == '__main__':
    # host='0.0.0.0' permite que otras PC en la red te vean
    app.run(host='0.0.0.0', port=5000, debug=True)