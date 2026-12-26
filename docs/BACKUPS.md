# Copias de seguridad

AdelIA guarda la salud de bebés. Una copia que solo vive en el mismo servidor no es una copia:
un disco roto, un robo o un incendio se llevan los datos y la copia a la vez. Por eso hay dos:

| Copia | Dónde | Qué | Cuánto tiempo |
|---|---|---|---|
| Diaria local | volumen `pgbackups` del mismo servidor (`backup` en `infra/docker-compose.prod.yml`) | la base de datos | 14 días |
| Diaria fuera | repositorio **privado** de GitHub, una *release* por copia (`scripts/adelia_backup.py`) | la base de datos y los archivos originales, cifrados | 30 días |

## Qué lleva la copia de fuera

- `db.dump`: `pg_dump --format=custom` de la base entera (cuentas, perfiles, documentos y su
  texto, notas, conversaciones, consentimientos).
- `blobs.tar`: cada archivo original que una madre puede volver a abrir (PDF, fotos, audios que
  ella subió). Lo genera `apps/api/scripts/blob_archive.py` dentro del contenedor de la API, con
  la misma regla que `GET /documents/{id}/file`.
- **No** lleva el audio de las consultas ni las notas de voz de Telegram: la DPIA los borra a las
  48 h de tener el texto (7 días si falla), y una copia de 30 días los guardaría más tiempo del
  que dice la política de privacidad. De cada consulta queda la transcripción, dentro de `db.dump`.
- `manifest.json`: tamaños y sha256 de lo anterior, para comprobar al restaurar.

## Cifrado y clave

Todo se cifra con [age](https://age-encryption.org) en el servidor antes de salir. El servidor
solo tiene la clave **pública**: no puede leer sus propias copias, y GitHub solo guarda texto
cifrado. La clave **privada** está en el Mac de Santiago:

    ~/.config/adelia-backup/age-identity.txt

**Guarda una copia de ese archivo en el gestor de contraseñas.** Si el Mac y el servidor se
pierden a la vez y la clave no está en otro sitio, las copias no sirven para nada.

La clave pública (la que va en el servidor) sale de la privada:

    age-keygen -y ~/.config/adelia-backup/age-identity.txt

## Instalar en el servidor (una vez)

1. `sudo apt install age`
2. Token de GitHub de grano fino: <https://github.com/settings/personal-access-tokens/new>.
   *Repository access*: solo `adelia-backups`. *Permissions*: *Contents*, *Read and write*.
   Caducidad: un año (apúntalo; cuando caduque, las copias fallan y el monitor avisa).
3. El archivo de configuración, solo legible por root:

       sudo install -m 600 -o root -g root /opt/adelia/infra/backup/adelia-backup.env.example /etc/adelia-backup.env
       sudo nano /etc/adelia-backup.env    # repo, clave pública y token

4. Desplegar con `scripts/deploy-prod.sh`: así el servidor tiene `scripts/adelia_backup.py` y la
   imagen de la API tiene `scripts/blob_archive.py`.
5. El temporizador (cada día a las 03:30):

       sudo cp /opt/adelia/infra/backup/adelia-backup.service /opt/adelia/infra/backup/adelia-backup.timer /etc/systemd/system/
       sudo systemctl daemon-reload
       sudo systemctl enable --now adelia-backup.timer

6. La primera copia, ya, y su resultado:

       sudo systemctl start adelia-backup.service
       journalctl -u adelia-backup -n 20

## Comprobar que se puede restaurar (desde el Mac)

Una copia que nadie ha restaurado es una suposición. El simulacro baja la última copia, comprueba
cada sha256, la descifra, la restaura en una base temporal del Postgres local
(`pnpm dev:infra`), comprueba que cada original que la base cita está en la copia y borra la
base temporal:

    ADELIA_BACKUP_REPO=santiagopatinoserna/adelia-backups python3 scripts/adelia_backup.py drill

En el Mac no hace falta token: el script usa la sesión de `gh`. Conviene hacerlo una vez al mes
y siempre después de cambiar algo de esto.

Otros comandos: `list` (las copias en GitHub), `check --max-age-hours 30` (lo usa el monitor),
`fetch --out DIR` (bajar y descifrar una sin restaurarla).

## Restaurar de verdad (servidor nuevo)

1. Levantar solo los datos, sin API ni web, para que nadie escriba mientras tanto:

       docker compose -f infra/docker-compose.prod.yml --env-file .env.prod up -d postgres minio minio-create-bucket

2. En una máquina con la clave privada:

       ADELIA_BACKUP_REPO=santiagopatinoserna/adelia-backups python3 scripts/adelia_backup.py fetch --out ./restaurar

3. Base de datos (en el servidor nuevo, con `restaurar/` copiado allí):

       docker exec -i infra-postgres-1 sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < restaurar/db.dump

4. Archivos, con la API ya arrancada (`... up -d api`; al arrancar aplica las migraciones que
   falten):

       docker exec -i infra-api-1 /app/.venv/bin/python scripts/blob_archive.py import < restaurar/blobs.tar

5. Arrancar el resto (`... up -d`) y borrar `restaurar/`: es la base en claro.
6. RGPD: la copia es de una fecha. Si alguien borró su cuenta o un documento después, vuelve a
   estar: hay que volver a borrarlo antes de abrir el servicio.

## Cuándo una copia no se publica ni se borra nada

Desde la revisión del 14 de diciembre de 2026 el script se para antes de publicar o de podar en
estos casos, y lo dice en el diario (`journalctl -u adelia-backup`):

- **El almacenamiento no devuelve ningún archivo y la base cita alguno** (cubo vacío tras recrear
  el volumen de MinIO, `S3_BUCKET` cambiado, una restauración sin el `import`). Antes se publicaba
  una copia con cero archivos, con código 0, y la poda borraba las que sí los tenían. Un archivo
  suelto que falte no para la copia: se cuenta como ausente.
- **Hay una copia con fecha más de una hora en el futuro**: uno de los relojes está mal y todas
  las edades se miden contra un reloj. No se poda nada hasta que alguien borre esa copia o el
  tiempo la alcance. `check` falla mientras tanto.
- **El reloj del servidor y el de GitHub no coinciden** (más de una hora). La copia se publica,
  porque una copia con mala fecha sigue siendo una copia, y no se poda nada. La hora de GitHub sale
  de la cabecera `Date` de sus respuestas. Sin este contraste, la noche en que el servidor iba 45
  días adelantado la copia recién hecha no parecía futura y se borraban las 29 anteriores.
- **Otra copia está en marcha** en la misma máquina (cerrojo en el directorio de trabajo).
- **`ADELIA_BACKUP_KEEP_DAYS` no es un número de días, 1 o más.**

Cada ejecución borra tres copias caducadas como mucho, las más antiguas primero. Una noche normal
caduca una; si hay más (una semana con el servidor parado, un `ADELIA_BACKUP_KEEP_DAYS` más corto)
el script dice cuántas quedan y las borra las noches siguientes.

Parada con `systemctl stop`, un reinicio o el límite de 6 h (SIGTERM, SIGHUP), la copia borra
antes sus archivos en claro. Lo que deje una muerte sin aviso (SIGKILL, un corte de luz) lo borra
la copia siguiente al empezar.

Cada copia lleva en sus notas cuántos originales contiene y cuántos faltaban en el
almacenamiento, y `check` lo imprime: `ok: adelia-..., hace 3 h; 412 originales, 0 ausentes en el
almacenamiento`. Con uno o más ausentes, `check` dice `faltan originales: ...` y sale con código 3,
y el monitor avisa: es el almacenamiento perdiendo archivos que solo estaban ahí.

`blob_archive.py` sale con código 3 cuando no puede hablar con el almacenamiento, y escribe solo
el tipo de error, nunca una clave ni un nombre de archivo. `--bucket ""` se rechaza: vacío era el
cubo de la aplicación.

## Vigilancia

`scripts/monitor-adelia.sh` (el monitor del Mac) comprueba una vez por hora que la última copia de
GitHub tiene menos de 30 h y avisa por Telegram una vez cuando no, y otra cuando vuelve a haberla.
Necesita `ADELIA_BACKUP_REPO` y `gh` en el PATH del plist (`scripts/com.godi.adelia-monitor.plist`).
Si durante seis comprobaciones seguidas no consigue preguntar a GitHub (sin red, `gh` sin sesión,
`python3` fuera del PATH de launchd) también avisa, y repite cada seis: antes se callaba para
siempre y un monitor muerto no decía nada el día que las copias paraban.

También avisa cuando a la última copia le faltaban originales en el almacenamiento (desde el 15 de
diciembre de 2026; antes solo se contaban). Lo dice una vez, otra si el número cambia y otra cuando
ya no falta ninguno, aparte del aviso de copia atrasada: un archivo perdido puede no volver nunca, y
no debe tapar el día en que las copias paren. Qué hacer, en la máquina que tiene la clave privada:

1. Saber cuáles son: `fetch --out DIR` y leer la lista `missing` del manifiesto que va dentro
   (`tar -xOf DIR/blobs.tar manifest.json`). Da la clave de cada archivo y su documento.
2. Buscar cada uno en una copia anterior, que lo tendrá si se perdió después de ella:
   `fetch --tag <una anterior> --out OTRO` y `tar -xf OTRO/blobs.tar "objects/<clave>"`.
3. Volver a subir a MinIO solo esos, cada uno con su clave. El `import` entero de una copia vieja
   no sirve para esto: devolvería también lo que las familias borraron después de aquella fecha.
4. Si no está en ninguna, el documento sigue en el historial con su texto y sin su original.
