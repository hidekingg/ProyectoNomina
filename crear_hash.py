from werkzeug.security import generate_password_hash

# Escribe aquí la contraseña que quieres encriptar
password_plano = "128Hidekikkdvak" 

# Esto genera el hash seguro
password_encriptado = generate_password_hash(password_plano)

print(f"Contraseña original: {password_plano}")
print(f"Contraseña encriptada para la BD: {password_encriptado}")
print("-" * 50)
print("SQL para actualizar usuario:")
print(f"UPDATE USUARIOS SET contrasena = '{password_encriptado}' WHERE id_plaza = TU_PLAZA;")