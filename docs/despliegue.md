# Despliegue en producción (Docker)

## Qué levanta

| Servicio   | Imagen               | Para qué |
|------------|----------------------|----------|
| `caddy`    | caddy:2              | HTTPS y reparto: `/api/*` al backend, el resto al frontend |
| `frontend` | nginx + Angular      | La interfaz ya compilada |
| `backend`  | Playwright + Python  | La API y los robots, con gunicorn |
| `db`       | mysql:8.4            | La base de datos |

## Puesta en marcha

```bash
cp config/produccion.env.ejemplo config/produccion.env
nano config/produccion.env          # dominio, contraseñas y credenciales de Mina
./scripts/desplegar.sh
```

El dominio debe apuntar ya al servidor y los puertos 80 y 443 estar libres: Caddy
saca el certificado solo en el primer arranque.

**Solo en red interna**, sin dominio público, hay dos formas.

- `DOMINIO=https://192.168.1.50` junto con `IP_HTTPS=192.168.1.50`
  (recomendada). Caddy crea su propia autoridad
  de certificación y firma con ella el HTTPS de esa IP. El puerto 80 redirige
  al 443. Cada PC que use la app tiene que confiar en esa autoridad una vez,
  como se explica abajo.
- `DOMINIO=http://192.168.1.50`. Caddy sirve en claro por el puerto 80. Funciona,
  pero Chrome avisa en **cada descarga** de que el archivo no es seguro y hay que
  pulsar *Conservar*.

La app detecta si llega por HTTPS o no y ajusta la cookie de sesión sola.

### Instalar el certificado en los PC (HTTPS en red interna)

Con la app ya levantada con `https://`:

```bash
./scripts/certificado.sh        # deja apertura-ca.crt en la carpeta del proyecto
```

Se copia ese archivo a cada PC con Windows (WinSCP, una carpeta compartida o un
USB) y se instala:

- Doble clic en `apertura-ca.crt` → **Instalar certificado** → **Equipo local** →
  **Colocar todos los certificados en el siguiente almacén** → **Entidades de
  certificación raíz de confianza** → Finalizar.
- O, en una consola de administrador: `certutil -addstore -f Root apertura-ca.crt`

Después se cierra Chrome del todo y se vuelve a abrir. Edge usa el mismo almacén;
Firefox tiene el suyo (Ajustes → Privacidad → Ver certificados → Importar).

El certificado vive en el volumen `caddy_datos`: no lo borres o habrá que repetir
la instalación en todos los PC. Ese archivo es solo la parte pública de la
autoridad, pero confiar en él significa confiar en lo que firme este Caddy:
instálalo solo en equipos de la empresa.

**Si el 443 ya está ocupado** por otra aplicación, se usa otro puerto:
`DOMINIO=https://192.168.1.50:8443` (`IP_HTTPS` sigue sin puerto) y en `docker-compose.yml`
`ports: ["80:80", "8443:8443"]`. Se entra por `https://192.168.1.50:8443/Apertura`
(el puerto 80 redirige solo).

La primera vez el backend crea las tablas y el usuario `admin` con clave `admin123`.
**Cámbiala nada más entrar.**

## Qué se guarda y dónde

| Ruta | Contenido |
|------|-----------|
| `logs/` | registros de auditoría en JSON |
| `storage/temp/` | trabajos en curso y zips de entrega |
| `backups/` | volcados de la base (`./scripts/respaldo.sh`) |
| volumen `datos_mysql` | los datos de MySQL |
| volumen `secretos` | la clave que firma las sesiones |

El volumen `secretos` importa: si se pierde, todas las sesiones abiertas se caen
y hay que volver a entrar.

## El captcha de Procesos judiciales

Esa consulta exige que una persona marque "No soy un robot". Para que se pueda hacer
desde el servidor, el contenedor del backend levanta una pantalla virtual (Xvfb) y la
publica por web con noVNC.

Cuando una consulta llega al captcha:

1. En la tabla de avance aparece el estado `CAPTCHA` y un botón **Abrir pantalla remota**.
2. Se abre `https://TU_DOMINIO/pantalla/`, que muestra el navegador del servidor.
3. Se marca la casilla, o se resuelve el reto de imágenes, y el proceso sigue solo.

Hay 3 minutos para hacerlo; pasados, esa cédula queda marcada y el lote continúa.

**Quién puede entrar ahí.** Caddy no deja pasar a `/pantalla/` sin una sesión abierta
en la app: por cada petición le pregunta a la propia API. Aun así, ten presente que
quien entra maneja un navegador dentro de tu servidor, así que trátalo como un acceso
sensible y no lo compartas fuera del equipo.

El visor solo escucha dentro del contenedor; no hay ningún puerto VNC expuesto al
exterior. El tamaño de la pantalla se cambia con `PANTALLA_TAMANO` en
`config/produccion.env`.

## Publicar bajo una subcarpeta

Por omisión la app se sirve en la raíz del dominio. Para publicarla en
`http://servidor/Apertura` hay **cuatro** sitios que deben coincidir, porque la ruta
queda grabada en el build de Angular:

| Archivo | Qué lleva |
|---|---|
| `docker/frontend.Dockerfile` | `npm run build -- --base-href /Apertura/` |
| `frontend/src/environments/environment.prod.ts` | `apiUrl: '/Apertura/api'` |
| `docker/Caddyfile` | las rutas `/Apertura/api/*`, `/Apertura/pantalla/*` y `/Apertura/*` |
| `tabla-avance.html` | el enlace a `/Apertura/pantalla/` |

Cambiar solo el Caddyfile da una pantalla en blanco: el navegador pide los archivos
en la raíz y no los encuentra. Tras cualquier cambio hay que reconstruir el frontend:

```bash
docker compose up -d --build frontend caddy
```

## Si ya hay otro servidor web en el puerto 80

Es frecuente: otro Apache, nginx o Caddy ocupando el 80 y el 443. Dos salidas.

**Publicar en otro puerto.** Lo menos intrusivo:

```yaml
    ports: ["8080:80"]
```

y se entra por `http://servidor:8080`.

**Ponerlo detrás del servidor que ya existe.** Se publica solo en local
(`ports: ["127.0.0.1:8080:80"]`), se pone `DOMINIO=:80` para que Caddy acepte
cualquier nombre de host, y el servidor de delante reenvía. Con Apache:

```apache
ProxyPass        /Apertura/pantalla/websockify ws://127.0.0.1:8080/Apertura/pantalla/websockify
ProxyPassReverse /Apertura/pantalla/websockify ws://127.0.0.1:8080/Apertura/pantalla/websockify
ProxyPass        /Apertura http://127.0.0.1:8080/Apertura
ProxyPassReverse /Apertura http://127.0.0.1:8080/Apertura
```

La regla del `websockify` va **antes** que la general, o la pantalla remota no
funciona: se aplica la primera que encaja. Requiere `a2enmod proxy proxy_http
proxy_wstunnel`.

## Base de datos fuera de Docker

Si MySQL ya existe en el servidor, se quita el servicio `db` del compose, se borra
el volumen `datos_mysql` y en el servicio `backend` se añade:

```yaml
    extra_hosts:
      - "host.docker.internal:host-gateway"
```

En `config/produccion.env`, `DB_HOST=host.docker.internal`. Y en MySQL,
`bind-address = 0.0.0.0` en `/etc/mysql/mysql.conf.d/mysqld.cnf`, seguido de
`systemctl restart mysql`: un contenedor no alcanza el `127.0.0.1` del servidor.

Eso deja la base escuchando en toda la red, así que conviene restringir el usuario
a las direcciones de Docker y cerrar el puerto:

```sql
RENAME USER 'sacardatos'@'%' TO 'sacardatos'@'172.%';
```

## Si el captcha rechaza respuestas correctas solo en el servidor

Fue lo que pasó en el primer despliegue: en un PC funcionaba y en el servidor Google
rechazaba hasta las respuestas correctas, incluso para entrar en google.com.

**La causa era la dirección de salida.** Docker, por defecto, no da IPv6 a los
contenedores, así que el navegador salía por la IPv4 pública, que el proveedor
comparte entre muchos clientes y que Google tenía marcada. El PC, en cambio, navegaba
por IPv6, con una dirección propia.

Por eso el `docker-compose.yml` activa IPv6 en la red de los contenedores. Para
comprobar por dónde sale el navegador del robot:

```bash
docker compose exec backend python3 -c "
from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b = p.chromium.launch(); pg = b.new_page()
    pg.goto('https://ifconfig.me/ip'); print(pg.inner_text('body').strip())
    b.close()
"
```

Tiene que salir una dirección IPv6 del servidor, no la IPv4. Si sale la IPv4:

- la red no se recreó: `docker compose down` y `docker compose up -d`;
- Docker es anterior a la 27, que no traduce IPv6 hacia fuera por defecto;
- el servidor no tiene IPv6: compruébalo con `curl -6 https://ifconfig.me`.

Ojo: comprobarlo con Python en vez de con el navegador da IPv4 aunque todo esté bien.
Con la dirección interna privada del contenedor, el sistema prefiere IPv4, pero
Chromium decide por su cuenta y usa IPv6.

**Para no estropear la dirección:** evita lotes enormes de Procesos judiciales seguidos.
Si Google marca también la IPv6 del servidor, volverá a pasar lo mismo.

## Operación diaria

```bash
docker compose logs -f backend     # ver qué está pasando
docker compose restart backend     # reiniciar solo la API
./scripts/respaldo.sh              # volcado de la base a backups/
docker compose down                # parar todo (los datos se conservan)
```

## Actualizar

```bash
git pull            # o copia los archivos nuevos
./scripts/desplegar.sh
```

Reconstruye las imágenes y reemplaza los contenedores. La base, los registros y la
clave de sesión se conservan.

## Si algo falla

**No carga la página o el certificado no sale.** `docker compose logs caddy`.
Casi siempre es el DNS todavía sin propagar o el puerto 80 ocupado por otro servicio.

**Dice usuario o contraseña incorrectos sin serlo.** Suele ser la base: mira
`docker compose logs backend`. Comprueba que `DB_PASSWORD` y `MYSQL_PASSWORD`
tengan el mismo valor en `config/produccion.env`.

**No deja iniciar sesión aunque la clave sea buena.** Entra siempre por la misma
dirección que pusiste en `DOMINIO`. Si la app se sirve por HTTPS pero entras por
`http://`, o al revés, la cookie de sesión no viaja.

**`tlsv1 alert internal error` o ERR_SSL_PROTOCOL_ERROR al entrar por IP.** Falta
`IP_HTTPS` en `config/produccion.env`, o no coincide con la IP de `DOMINIO`.
Después de cambiarla: `docker compose up -d --force-recreate caddy`.

**Un robot falla en todas las cédulas.** Normalmente es la página de origen caída
o bloqueando al servidor. En `storage/temp/` quedan capturas del error.
