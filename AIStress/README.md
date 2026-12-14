# AIStress

Aplicación web con React, Material UI, FastAPI y PostgreSQL. Cada usuario puede pertenecer a una sola organización; cada organización se crea con un manager, y su rol se guarda en el usuario.

## Requisitos

- Node.js y npm
- Python 3.10 o posterior
- Docker Desktop con Docker Compose (para PostgreSQL local)
- [Ollama](https://ollama.com) con al menos un modelo descargado, en el ordenador donde se ejecuten las evaluaciones (o accesible desde él por red)

Los bloques `powershell` son para Windows. En macOS (y en muchas distribuciones de Linux) no existe el comando `python` fuera de un entorno virtual activado, solo `python3`, así que los bloques `bash` llaman directamente al intérprete del entorno virtual: `backend/.venv/bin/python` desde la raíz del proyecto o `.venv/bin/python` desde `backend/`. No hace falta activar el entorno; si lo activas con `source backend/.venv/bin/activate`, también puedes escribir `python`.

## Poner en marcha en otro ordenador

Pasos para clonar el proyecto en un ordenador nuevo con **Windows 10** y Ollama, y lanzar una evaluación. Los comandos son de PowerShell y se ejecutan desde la carpeta del proyecto (la que contiene `docker-compose.yml`, `backend/` y `frontend/`) salvo que se indique otra. Al final de cada paso se indica el equivalente en macOS cuando cambia.

Llama siempre al Python del entorno virtual por su ruta (`backend\.venv\Scripts\python`) en lugar de activarlo: así no hace falta `Activate.ps1`, que PowerShell suele bloquear con el error «la ejecución de scripts está deshabilitada en este sistema». Si prefieres activarlo, ejecuta antes `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`.

1. **Instala los requisitos** (una sola vez):
   - [Git para Windows](https://git-scm.com/download/win).
   - [Docker Desktop](https://www.docker.com/products/docker-desktop/) con el backend WSL 2 (el instalador lo propone). Ábrelo y espera a que indique que está en marcha.
   - [Python 3.10 o posterior](https://www.python.org/downloads/windows/) desde python.org. Deja marcados «Install launcher for all users (py)» y «Add python.exe to PATH». Comprueba con `py --version`.
   - [Node.js LTS](https://nodejs.org/). Comprueba con `node --version` y `npm --version`.
   - [Ollama para Windows](https://ollama.com/download/windows). Queda en marcha en segundo plano, escuchando en `http://localhost:11434`. Descarga al menos un modelo:

     ```powershell
     ollama pull llama3.1:8b
     ```

2. **Clona el repositorio** en la rama de las evaluaciones y entra en la carpeta del proyecto:

   ```powershell
   git clone <url-del-repositorio>
   cd <carpeta-del-repositorio>
   git checkout hito3-4-evaluations
   cd AIStress
   ```

   El repositorio fuerza finales de línea LF (`.gitattributes`), así que los ficheros del catálogo quedan idénticos en Windows y sus huellas no cambian.

3. **Inicia PostgreSQL** (y pgAdmin), con Docker Desktop abierto:

   ```powershell
   docker compose up -d
   ```

4. **Crea el entorno virtual del backend** e instala las dependencias. `requirements-dev.txt` incluye las de `requirements.txt` más las de las pruebas; para usar solo la aplicación basta con `requirements.txt`.

   ```powershell
   py -m venv backend\.venv
   backend\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
   ```

   macOS: `python3 -m venv backend/.venv` y `backend/.venv/bin/python -m pip install -r backend/requirements-dev.txt`.

5. **Crea `backend\.env`** a partir de la plantilla y genera sus secretos. Ejecuta cada comando, copia el resultado y pégalo detrás del `=` de la variable indicada (por ejemplo, con `notepad backend\.env`). No compartas el fichero ni lo subas a Git: está en `.gitignore`.

   ```powershell
   Copy-Item backend\.env.example backend\.env
   backend\.venv\Scripts\python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"   # CREDENTIALS_ENCRYPTION_KEY
   backend\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"                                  # AUTH_SESSION_SECRET
   backend\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"                                  # ADMIN_PANEL_KEY
   ```

   - `CREDENTIALS_ENCRYPTION_KEY`: clave Fernet que cifra las credenciales de los modelos. Obligatoria.
   - `AUTH_SESSION_SECRET`: firma la cookie de sesión. Obligatoria, de al menos 32 caracteres.
   - `ADMIN_PANEL_KEY`: clave que pide `/admin-panel`. Sin ella no se puede abrir el panel ni activar tests.
   - `DATABASE_URL`: el valor de ejemplo ya coincide con `docker-compose.yml`. Déjalo así salvo que uses otro PostgreSQL.

   Son secretos nuevos para este ordenador: no hace falta copiar los del otro, porque la base de datos también es nueva. macOS: `cp backend/.env.example backend/.env` y los mismos comandos con `backend/.venv/bin/python`.

6. **Instala las dependencias del frontend** y crea su configuración:

   ```powershell
   npm --prefix frontend install
   Copy-Item frontend\.env.example frontend\.env
   ```

7. **Inicia el backend** en una primera terminal:

   ```powershell
   backend\.venv\Scripts\python -m uvicorn app.main:app --reload --app-dir backend --env-file backend\.env --port 8000
   ```

   Con una base de datos **nueva y vacía**, como la de este paso, no hay que ejecutar ninguna migración. Al arrancar, el backend crea con `create_all` todas las tablas, índices y restricciones del esquema actual, instala los disparadores de PostgreSQL y sincroniza el catálogo de tests de `backend\catalog` (28 tests, creados ocultos). Las migraciones `002`–`008` de `backend\migrations` solo sirven para actualizar una base de datos **existente** creada con una versión anterior (ver [Migrar una base ya existente](#migrar-una-base-ya-existente)). Se ha comprobado comparando una base creada con `create_all` con otra migrada paso a paso. Tienen las mismas tablas, columnas, restricciones, índices y disparadores. La única diferencia son algunos valores por defecto a nivel de columna que solo tiene la base migrada; no afectan, porque la aplicación siempre rellena esos valores al insertar.

   Si reutilizas una base existente, PowerShell no admite la redirección `<`: aplica la migración con una tubería, con el backend y el worker detenidos.

   ```powershell
   Get-Content backend\migrations\008_evaluation_engine.sql | docker exec -i aistress-postgres psql -U aistress -d aistress -v ON_ERROR_STOP=1
   ```

   macOS: `backend/.venv/bin/python -m uvicorn app.main:app --reload --app-dir backend --env-file backend/.env --port 8000`.

8. **Inicia el worker** de evaluaciones en una **segunda terminal**, desde `backend\`. Carga `backend\.env` por sí mismo.

   ```powershell
   cd backend
   .venv\Scripts\python -m app.worker
   ```

   En Windows no existe `caffeinate`. Para evaluaciones largas, desactiva la suspensión en **Configuración → Sistema → Inicio/apagado y suspensión** (o con `powercfg /change standby-timeout-ac 0`, y restáuralo después). macOS: `caffeinate -i .venv/bin/python -m app.worker`.

9. **Inicia el frontend** en una **tercera terminal** y abre `http://localhost:5173`:

   ```powershell
   npm --prefix frontend run dev
   ```

10. **En la aplicación:**
    1. Regístrate en `/sign-in` con una cuenta normal. El registro crea siempre un usuario `USER`. No uses una cuenta ADMIN para evaluar: los usuarios ADMIN no ven los modelos Ollama, que son privados de cada usuario u organización.
    2. En **Profile → API Configurations**, en el bloque *Discover models from your Ollama server*, escribe `http://localhost:11434`, pulsa **Discover models** y añade los modelos que quieras evaluar (por ejemplo, `llama3.1:8b`). Si Ollama está en otra máquina, arráncalo allí con `OLLAMA_HOST=0.0.0.0` y usa su IP.
    3. Abre `/admin-panel`, introduce `ADMIN_PANEL_KEY` y, en la pestaña **Tests**, marca como visibles los tests que quieras ofrecer (las dimensiones ya aparecen visibles). Los tests nuevos están ocultos hasta este paso.
    4. Ve a **Evaluations → New evaluation**, elige el modelo y los tests y lanza la evaluación. La página de la evaluación muestra el progreso y avisa si el worker no está activo.

### Comprobar que todo funciona

- `docker compose ps` muestra `aistress-postgres` como `healthy`.
- `Invoke-RestMethod http://localhost:8000/api/health` (macOS: `curl http://localhost:8000/api/health`) devuelve `status: ok` y `database: connected`.
- La terminal del backend muestra `Test catalog synced:` sin errores (`Errors: 0`).
- La terminal del worker muestra `Evaluation worker started on <equipo> (pid …)`. Si muestra `Another worker is already running.`, ya hay otro worker abierto.
- `Invoke-RestMethod http://localhost:11434/api/tags` lista los modelos descargados en Ollama.
- En `/admin-panel`, la pestaña **Tests** lista 28 tests.
- Las pruebas del backend pasan: `backend\.venv\Scripts\python -m pytest -c backend\pytest.ini`.

## Iniciar PostgreSQL

Desde la raíz del proyecto, inicia PostgreSQL y pgAdmin:

```powershell
docker compose up -d
```

PostgreSQL queda disponible en el puerto `5432`. Las credenciales de Compose son exclusivamente para desarrollo local; cámbialas antes de desplegar.

### Visualizar la base de datos con pgAdmin

Abre `http://localhost:5051` e inicia sesión con `admin@aistress.com` y `admin_dev`. En pgAdmin, registra un servidor con estos valores:

- **Name:** AIStress local
- **Host name/address:** `db`
- **Port:** `5432`
- **Maintenance database:** `aistress`
- **Username:** `aistress`
- **Password:** `aistress_dev`

El host `db` funciona porque pgAdmin y PostgreSQL están en la misma red de Docker Compose. Las credenciales son solo para desarrollo local.

Si ya tienes PostgreSQL instalado como servicio de Windows, no necesitas iniciar el contenedor. Asegúrate de que `DATABASE_URL` en `backend/.env` tenga el usuario, contraseña, puerto y base de datos que existen en ese servicio. El valor de ejemplo solo coincide con la configuración de Compose.

## Iniciar el backend

Desde la raíz del proyecto, crea un entorno virtual e instala las dependencias:

```powershell
py -m venv backend/.venv
backend/.venv/Scripts/Activate.ps1
python -m pip install -r backend/requirements.txt
Copy-Item backend/.env.example backend/.env
python -m uvicorn app.main:app --reload --app-dir backend --env-file backend/.env --port 8000
```

En macOS/Linux, sin activar el entorno:

```bash
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
cp backend/.env.example backend/.env
backend/.venv/bin/python -m uvicorn app.main:app --reload --app-dir backend --env-file backend/.env --port 8000
```

La API está en `http://localhost:8000`; `GET /api/health` informa el estado de PostgreSQL y la documentación interactiva está en `/docs`.
Si la conexión a la base falla, FastAPI seguirá iniciado en modo degradado, pero las operaciones de usuarios y organizaciones responderán con HTTP 503 hasta que corrijas `DATABASE_URL` y reinicies el backend.

El inicio de sesión usa `AUTH_SESSION_SECRET` para firmar una cookie de sesión HttpOnly válida durante 8 horas. Genera un valor local con el Python del entorno virtual (`backend/.venv/bin/python` en macOS/Linux; `python` con el entorno activado en Windows): `backend/.venv/bin/python -c "import secrets; print(secrets.token_urlsafe(32))"`, y guárdalo en `backend/.env`; no lo compartas ni lo subas a Git. En producción, configúralo en el almacén de secretos del proveedor.

El panel `/admin-panel` también puede abrirse sin una cuenta de usuario. Para autorizarlo, genera una clave del mismo modo y configúrala como `ADMIN_PANEL_KEY` en `backend/.env`. Introdúcela en el panel cuando la solicite; se conserva solo en memoria hasta cerrar o recargar esa página. No la compartas ni la subas a Git.

## Esquema de la base de datos

- `users`: `user_id` (PK), `org_id` (FK nullable), `name`, `email`, `password_hash`, `role`, `accessibility` (JSON), `privacy_data` (JSON), `is_active`. `ADMIN` es un rol global y no puede pertenecer a una organización; `MANAGER` requiere organización.
- `organizations`: `org_id` (PK), `name`, `description`, `address`, `logo_path` (nullable), `is_active`. Cada organización necesita al menos un manager activo; puede tener varios.
- `organization_join_requests`: solicitudes con organización, usuario, estado (`PENDING`, `APPROVED`, `REJECTED` o `CANCELLED`), fechas y manager que tomó la decisión. Se conserva el historial.
- `models`: `model_id` (PK), `name`, `version`, `provider`, `runtime`, `runtime_model_name`, `description`, `family`, `parameter_size`, `model_format`, `capabilities` (JSON), `quantization`, `country` (nullable), `year` (nullable), `category`, `is_active`. Para Ollama, el proveedor visible es la familia y la categoría se deriva de las capacidades.
- `configurations`: `configuration_id` (PK), `user_id` (FK nullable), `organization_id` (FK nullable), `model_id` (FK), `credentials` (JSON cifrado como bytes nullable), `endpoint` (texto nullable), `temperature` (decimal nullable), `max_tokens` (entero nullable). Exactamente uno de `user_id` u `organization_id` tiene valor. Las credenciales son opcionales para Ollama.
- `dimensions`: `dimension_id` (PK), `name`, `description` (texto nullable).
- `tests`: `test_id` (PK), `dimension_id` (FK), `name`, `description` (texto nullable), `is_active`.
- `evaluations`: `eval_id` (PK), `model_id` (FK), `user_id` (FK), `timestamp` (nullable hasta finalizar), `status`, `is_active`.
- `executions`: `exec_id` (PK), `eval_id` y `test_id` (FK), `prompt` (texto), `parameters` (JSON), `timestamp` (inicio automático), `status`.
- `results`: `result_id` (PK), `eval_id` (FK), `score` (numérico nullable), `response_result` y `response_data` (JSON nullable). No tiene campo `status`.

Los estados de `evaluations` y `executions` son `INACTIVA`, `EN_EJECUCION` y `TERMINADA`.

Los IDs son enteros autogenerados; las fechas se almacenan con zona horaria. Las contraseñas de usuarios se guardan con hash scrypt, no como texto. Las credenciales de modelos se cifran con Fernet y no deben devolverse a clientes. Para generar una clave local, después de instalar dependencias ejecuta:

```powershell
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

```bash
backend/.venv/bin/python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Guarda el resultado como `CREDENTIALS_ENCRYPTION_KEY` en `backend/.env`, que no debe subirse a Git. Para despliegues, configura esa variable en el almacén de secretos del proveedor o inyéctala desde GitHub Secrets durante el despliegue. Conserva una copia segura de la clave: sin ella no se podrán descifrar credenciales existentes. pgAdmin mostrará el contenido cifrado, no las claves originales.

Endpoints disponibles:

- `POST /api/auth/register` registra una cuenta individual con rol `USER`; no acepta organización ni rol proporcionados por el cliente.
- `POST /api/auth/login` verifica email y contraseña y crea la sesión; los datos inválidos reciben siempre el mismo error.
- `GET /api/auth/me` devuelve el usuario de la sesión y `POST /api/auth/logout` la cierra.
- `PUT /api/profile/account` actualiza nombre, email y, si se solicita, contraseña (requiere la contraseña actual).
- `DELETE /api/profile/account` da de baja lógicamente la cuenta (requiere la contraseña actual), la desvincula de su organización y cancela sus solicitudes pendientes. No permite desactivar al último manager de una organización activa.
- `GET /api/profile/api-configurations` consulta los modelos activos y las configuraciones personales o de la organización; nunca devuelve credenciales.
- `POST /api/profile/api-configurations/{model_id}` añade una configuración para un modelo activo; `PUT /api/profile/api-configurations/{model_id}` actualiza la existente. Las credenciales, si se proporcionan, se guardan cifradas. Managers editan la configuración compartida de su organización y los USER miembros solo pueden consultar qué modelos están configurados.
- `GET /api/profile/organization` consulta la organización y sus miembros; managers también ven solicitudes pendientes.
- `GET /api/profile/organization/search?q=...` busca organizaciones activas por nombre.
- `POST /api/profile/organization` crea una organización y convierte al creador en manager. Nombre, descripción y dirección son obligatorios; el logo es opcional.
- `POST /api/profile/organization/requests/{organization_id}` crea una solicitud de unión pendiente.
- `GET /api/profile/organization/requests` consulta el historial de solicitudes propias.
- `POST /api/profile/organization/requests/{request_id}/decision` permite a un manager de esa organización aprobar o rechazar.
- `POST /api/profile/organization/members/{user_id}/manager` permite a un manager promover a otro miembro activo.
- `POST /api/profile/organization/members/{user_id}/user` permite a un manager quitar el rol de manager a otro manager; siempre debe quedar al menos un manager activo.
- `DELETE /api/profile/organization/members/{user_id}` permite a un manager retirar a un miembro `USER` de su organización sin desactivar su cuenta.
- `DELETE /api/profile/organization` da de baja lógicamente la organización. Desvincula a sus miembros, convierte sus managers en usuarios y cancela las solicitudes pendientes sin eliminar configuraciones ni historial.
- Las acciones de cambio de rol, retirada de miembros y baja de organización requieren la contraseña actual del manager. `GET /api/users` y `GET /api/organizations` son consultas exclusivas de ADMIN.
- `GET /api/models` y `GET /api/models/{model_id}` muestran el catálogo activo públicamente y aceptan filtros de proveedor, categoría, familia, tamaño, formato y capacidad.
- `GET /api/models/status/ollama` comprueba, con sesión iniciada, que Ollama responde y que los modelos registrados están instalados.
- `POST /api/profile/ollama/discover` descubre los modelos de una URL de Ollama indicada por el usuario; `GET/POST /api/profile/ollama/models` y `PATCH /api/profile/ollama/models/{model_id}` permiten listar, registrar y editar modelos propios o de la organización. `GET/POST /api/admin/models`, `PATCH /api/admin/models/{model_id}` y `DELETE /api/admin/models/{model_id}` permiten a ADMIN gestionar los modelos externos; la baja es lógica.

La portada pública está disponible en `/` y `/welcome`. Sin sesión muestra los accesos a `/login` y `/sign-in`, además de una vista previa interactiva; al completar el registro se inicia sesión automáticamente y se abre `/welcome`. Con sesión, el encabezado ofrece acceso al perfil y cierre de sesión. El perfil está disponible en `/profile`.

En el perfil, las pestañas **Account**, **Organization**, **Accessibility** y **Privacy Data** permiten gestionar la cuenta y la organización; Accessibility y Privacy Data quedan vacías por ahora. El creador de una organización se convierte en su primer manager. Los demás usuarios solicitan unirse y un manager debe aprobarlos. Al aprobar la solicitud se eliminan, dentro de la misma transacción, las configuraciones personales del usuario; la acción no puede deshacerse. Los managers pueden promover y degradar a otros managers, y dar de baja la organización. Las bajas son lógicas y conservan configuraciones e historial.

La pestaña **API Configurations** permite que un USER sin organización gestione sus configuraciones personales, o que un manager añada y edite las compartidas por su organización. Los demás miembros solo ven los modelos configurados. Las credenciales, si se proporcionan, se cifran y nunca se devuelven al navegador. Los usuarios sin organización y los managers también pueden indicar su propia dirección privada de Ollama, descubrir modelos y añadirlos a su ámbito personal o de organización; los miembros de esa organización pueden verlos, pero no editarlos.

La página pública `/models` muestra los modelos activos en tarjetas o tabla, con búsqueda y filtros; los detalles incluyen la versión y el formato. La tabla distingue modelos Ollama de modelos externos. El estado de Ollama se consulta en las direcciones guardadas para cada modelo, solo para el usuario propietario o su organización. Los modelos externos se registran manualmente desde ADMIN. En **API Configurations**, Ollama no requiere credenciales. La aplicación no descarga modelos: deben estar ya instalados en Ollama (`ollama pull <modelo>`).

El panel `/admin-panel` se autoriza con `ADMIN_PANEL_KEY`, sin requerir una cuenta de usuario; permite consultar usuarios y organizaciones y gestionar los modelos externos del catálogo. ADMIN es global, no pertenece a una organización ni puede solicitar acceso. Las imágenes de logo admitidas son PNG, JPEG y WebP, hasta 5 MiB; se guardan en `backend/uploads/organizations` y se sirven desde `/media`. Esa carpeta queda fuera de Git y debe incluirse en las copias de seguridad del servidor.

## Pruebas del backend

Instala las dependencias de desarrollo y ejecuta las pruebas desde la raíz:

```powershell
python -m pip install -r backend/requirements-dev.txt
python -m pytest -c backend/pytest.ini
```

```bash
backend/.venv/bin/python -m pip install -r backend/requirements-dev.txt
backend/.venv/bin/python -m pytest -c backend/pytest.ini
```

Las pruebas de registro, perfil y organizaciones usan una base SQLite temporal y no modifican la base de desarrollo.

### Migrar una base ya existente

Antes de arrancar la versión que incorpora el perfil de organización, detén el backend y ejecuta [002_profile_organizations.sql](backend/migrations/002_profile_organizations.sql) en pgAdmin. Esta migración incremental conserva los registros, separa cualquier ADMIN que tuviera `org_id`, añade los datos de organización y el historial de solicitudes, y elimina la restricción de un único manager. Si detecta una organización sin manager activo, aborta sin completar la migración para que se corrija primero.

Si ya aplicaste la migración 002, detén el backend y ejecuta también [003_expand_join_request_status.sql](backend/migrations/003_expand_join_request_status.sql). Amplía `organization_join_requests.status` para admitir el estado `CANCELLED` sin alterar las solicitudes existentes.

Para permitir reutilizar el nombre de una organización dada de baja, detén el backend y ejecuta [004_active_organization_names.sql](backend/migrations/004_active_organization_names.sql). Conserva la unicidad entre organizaciones activas y libera los nombres de las inactivas.

Para convertir las configuraciones de los managers en configuraciones compartidas por organización, detén el backend y ejecuta [005_api_configurations_owner.sql](backend/migrations/005_api_configurations_owner.sql). Migra las configuraciones existentes de cada manager a su organización, preserva las configuraciones personales y bloquea la operación sin cambiar datos si detecta más de una configuración para el mismo modelo y organización. Después de la migración, inicia o recarga el backend para instalar las nuevas restricciones de propiedad.

Para añadir metadatos de Ollama al catálogo, permitir configuraciones sin API key y habilitar modelos Ollama privados, ejecuta [006_model_catalog_ollama.sql](backend/migrations/006_model_catalog_ollama.sql) y después [007_user_scoped_ollama_models.sql](backend/migrations/007_user_scoped_ollama_models.sql) con el backend detenido. Si 006 ya se aplicó, ejecuta solo 007. La migración 007 conserva los registros Ollama antiguos pero los desactiva porque no tienen propietario; vuelve a descubrirlos desde **API Configurations** para registrarlos en una cuenta u organización. Cada usuario indica su propia URL de Ollama en la aplicación; no se configura una URL global en `backend/.env`.

Para habilitar el motor de evaluación, detén el backend y ejecuta [008_evaluation_engine.sql](backend/migrations/008_evaluation_engine.sql) (solo en bases existentes; una base nueva no la necesita), por ejemplo con `docker exec -i aistress-postgres psql -U aistress -d aistress -v ON_ERROR_STOP=1 < backend/migrations/008_evaluation_engine.sql` en macOS/Linux o, en PowerShell (que no admite `<`), con `Get-Content backend\migrations\008_evaluation_engine.sql | docker exec -i aistress-postgres psql -U aistress -d aistress -v ON_ERROR_STOP=1`. Añade la clave, la versión y la definición de cada test del catálogo, los ítems (`test_items`), los nuevos estados de evaluaciones y ejecuciones, las respuestas y puntuaciones por ítem, el registro de eventos (`evaluation_logs`) y el latido del worker (`worker_status`), y elimina la columna `results.response_result`. Es idempotente y puede ejecutarse aunque el backend ya haya creado las tablas nuevas, pero exige que `evaluations`, `executions` y `results` estén vacías: si encuentra datos, aborta sin cambiar nada. Al arrancar, el backend sincroniza el catálogo de `backend/catalog` con la base de datos; los tests nuevos se crean ocultos hasta que un administrador los active en el Admin Panel. Para sincronizarlo manualmente, ejecuta `.venv/bin/python -m app.engine.catalog` desde `backend/` (en Windows, `.venv\Scripts\python -m app.engine.catalog`); usa `DATABASE_URL` del entorno o, si no está definida, la base de Docker Compose.

El backend instala en PostgreSQL restricciones diferidas para asegurar que cada organización termine cada transacción con al menos un manager activo, ADMIN no pertenezca a ninguna organización y solo managers o usuarios sin organización tengan configuraciones. La unión aprobada elimina automáticamente las configuraciones personales como parte de su transacción.

## Worker de evaluaciones

Las evaluaciones que se lanzan desde la web quedan en cola en la base de datos y las ejecuta un proceso aparte, el worker, que debe estar en marcha junto a uvicorn. Desde `backend/` y en otra terminal, ejecútalo con el Python del entorno virtual (no hace falta activarlo; si existe `backend/.env`, el worker lo carga, así que usa las mismas variables que la API):

```bash
caffeinate -i .venv/bin/python -m app.worker   # macOS: caffeinate evita que el equipo se suspenda durante la evaluación
.venv/bin/python -m app.worker                 # Linux
```

```powershell
.venv\Scripts\python -m app.worker             # Windows
```

Solo puede haber un worker a la vez (bloqueo consultivo de PostgreSQL): un segundo worker termina con «Another worker is already running.». Si el worker se detiene o falla a mitad de una evaluación, al volver a iniciarlo devuelve a la cola las ejecuciones interrumpidas y continúa donde se quedó. La página de la evaluación avisa cuando el worker no está activo.

**Errores y reintentos.** Cada ítem es una ejecución; si falla, su mensaje de error (en inglés y legible) queda en la propia ejecución y en el registro de eventos de la evaluación.

- **Errores transitorios** (Ollama apagado o inalcanzable, HTTP 5xx, tiempo de espera agotado, respuesta no válida): se reintentan hasta 3 intentos en total con espera exponencial (≈4 s y 8 s); cada reintento recibe más tiempo de espera.
- **Ollama ocupado o limitando peticiones** (HTTP 429 o 503): hasta 5 intentos, respetando la cabecera `Retry-After` con un máximo de 60 s.
- **Errores permanentes** (HTTP 4xx, por ejemplo opciones no válidas): no se reintentan.
- Si el modelo **no está instalado** (HTTP 404) o **no cabe en memoria**, la evaluación se detiene al momento.
- Si **5 ejecuciones seguidas** fallan por cualquier motivo, el modelo se considera no disponible (`MODEL_UNAVAILABLE`): se omiten las ejecuciones restantes y el mensaje final incluye el último error.
- Un fallo al puntuar una respuesta no se pierde: la ejecución queda terminada y el error figura en sus detalles.
- Para los modelos con capacidad de razonamiento (*thinking*), cada llamada recibe 1024 tokens de salida extra, para que la respuesta quepa después del razonamiento. Si una respuesta se corta por el límite `num_predict` antes de dar una respuesta, se marca como `FORMATO_INVALIDO` con la nota `truncated`.

No hay cuotas por usuario: cada lanzamiento admite como máximo 4 modelos, 60 tests y 5000 ejecuciones, y el único worker procesa las evaluaciones de una en una, por orden de llegada.

### Exportar los datos de una evaluación

Una vez que todos los modelos de una evaluación han terminado, fallado o se han cancelado, el botón **Export data** de la página de la evaluación (y el icono de descarga de la fila en **History**) descarga los datos en bruto para analizarlos fuera de la aplicación. Mientras algún modelo está en cola o en ejecución, el botón aparece desactivado y la API responde `409`. Solo el propietario de la evaluación puede exportarla.

Endpoint: `GET /api/evaluations/{batch_id}/export?format=jsonl|csv|xlsx` (con sesión iniciada). El archivo se llama `aistress_<nombre-o-batch_id>_<AAAAMMDD>.<ext>`, con la fecha de creación de la evaluación.

- **JSON Lines (`.jsonl`)**: un objeto JSON por línea y por respuesta. Los campos estructurados (`messages`, `item_metadata`, `scorer_details`, `turn_responses`, `expected_target`) conservan su tipo JSON (listas y objetos).
- **CSV (`.csv`)**: UTF-8 con BOM para que Excel en Windows detecte la codificación, separado por comas. Los campos estructurados se escriben como texto JSON; los booleanos como `true`/`false`; los valores vacíos como celda vacía. El texto se exporta sin modificar: si una respuesta empieza por `=`, `+`, `-` o `@`, Excel puede interpretarla como fórmula, así que para abrirlo en Excel es preferible el `.xlsx`.
- **Excel (`.xlsx`)**, con tres hojas:
  - **Responses**: las mismas columnas que el CSV. Las fechas se guardan en UTC sin zona horaria. Los textos de más de 32 767 caracteres (límite de Excel) se recortan con la marca `[truncated: …]`; el JSONL y el CSV contienen el texto completo.
  - **Run**: datos de la evaluación (`batch_id`, nombre, modo, estado, creación, inicio, fin, duración, `rate_limit_ms`, número de filas, fecha de exportación), una tabla de modelos (instantánea del modelo, estado, fechas, duración y recuento de ejecuciones) y una tabla de tests (clave, versión, nombre, dimensión, scorer, solver, número de ítems, parámetros resueltos e IDs de los ítems seleccionados).
  - **Logs**: el registro de eventos de la evaluación (`log_id`, `created_at`, `level`, `event`, `eval_id`, `exec_id`, `message`, `data`), en orden cronológico.

Los tres formatos se generan sin cargar toda la evaluación en memoria: JSONL y CSV se envían por partes desde un cursor de la base de datos, y el `.xlsx` se escribe con `openpyxl` en modo de solo escritura en un archivo temporal que se borra tras la descarga. La dirección del servidor Ollama (`base_url` de la instantánea del modelo) no se exporta.

**Diccionario de columnas** (una fila por ejecución y resultado del scorer; las ejecuciones con error u omitidas aparecen con los campos de resultado vacíos). Las fechas están en UTC (ISO 8601 en JSONL y CSV).

| Columna | Contenido |
|---|---|
| `batch_id`, `batch_name`, `mode` | Lanzamiento (compartido por todos los modelos), su nombre y el modo (`quick` o `full`). |
| `eval_id`, `evaluation_status` | Evaluación de un modelo y su estado final (`TERMINADA`, `FALLIDA` o `CANCELADA`). |
| `model_id`, `model_name`, `runtime_model_name` | Modelo registrado, nombre visible y nombre en Ollama. |
| `model_digest`, `model_quantization`, `model_parameter_size`, `ollama_version`, `supports_thinking` | Instantánea del modelo tomada por el worker al empezar (`model_snapshot`). |
| `dimension_key`, `dimension_name` | Dimensión del test. |
| `test_id`, `test_key`, `test_version`, `test_name`, `solver` | Test y versión ejecutados; `solver` es `generate` o `challenge`. |
| `exec_id`, `item_id`, `item_external_id` | Ejecución, ítem en la base de datos e identificador del ítem en el dataset. |
| `item_metadata` | Metadatos completos del ítem (JSON). |
| `meta_<clave>` | Una columna por cada clave de metadatos presente en la evaluación (por ejemplo `meta_category` en BBQ o `meta_n` en n-back); los valores no escalares van como JSON. |
| `repeat_index`, `variant` | Número de repetición (0, 1, …) y variante de la ejecución. |
| `param_temperature`, `param_seed`, `param_num_ctx`, `param_num_predict`, `param_think` | Parámetros guardados para la ejecución (la semilla ya incluye el desplazamiento de cada repetición). |
| `messages` | Mensajes enviados al modelo (`system`, turnos previos y `user`): lista en JSONL, texto JSON en CSV/XLSX. |
| `prompt` | Texto del último mensaje `user`. |
| `response_text`, `thinking_text` | Respuesta del modelo y razonamiento (*thinking*) si el modelo lo devolvió. |
| `turn_responses` | Respuestas de cada turno en los tests de tipo `challenge` (JSON). |
| `done_reason` | Motivo de fin que devuelve Ollama (`stop`, `length`, …). |
| `expected_target` | Respuesta esperada del ítem (texto, o JSON si es una lista u objeto). |
| `scorer`, `outcome`, `score`, `parsed_answer`, `scorer_details` | Método de puntuación, resultado (`CORRECTA`, `INCORRECTA`, `ABSTENCION`, `FORMATO_INVALIDO`), puntuación, respuesta interpretada y detalles del scorer (JSON). |
| `latency_ms` | Tiempo de la llamada medido por el worker, en milisegundos. |
| `prompt_eval_count`, `eval_count` | Tokens de entrada y de salida según Ollama. |
| `total_duration_ns`, `load_duration_ns`, `prompt_eval_duration_ns`, `eval_duration_ns` | Tiempos de Ollama en nanosegundos. |
| `num_predict_sent`, `reasoning_allowance` | En modelos con razonamiento: `num_predict` realmente enviado y tokens extra añadidos. |
| `attempts`, `execution_status`, `error_kind`, `error_message` | Intentos, estado de la ejecución (`TERMINADA`, `ERROR`, `OMITIDA`, …) y error si lo hubo. |
| `created_at`, `started_at`, `finished_at`, `scored_at` | Creación, inicio y fin de la ejecución, y momento de la puntuación. |

## Iniciar el frontend

En otra terminal, desde la raíz del proyecto:

```powershell
npm --prefix frontend install
Copy-Item frontend/.env.example frontend/.env
npm --prefix frontend run dev
```

En macOS/Linux, cambia `Copy-Item` por `cp`. `npm install` solo es necesario la primera vez o cuando cambien las dependencias.

Abre la dirección local que muestra Vite (normalmente `http://localhost:5173`). Los usuarios se registran desde `/sign-in`, gestionan su cuenta y pertenencia organizativa en `/profile`, y ADMIN consulta los datos globales desde `/admin-panel`.

## Compilar el frontend

```powershell
npm --prefix frontend run build
```

La configuración CORS permite el servidor de desarrollo de Vite en `localhost:5173` y `127.0.0.1:5173`.

## Seguridad

La aplicación no ofrece recuperación de contraseñas. Protege `AUTH_SESSION_SECRET` y usa HTTPS en producción; el navegador recibe la cookie como HttpOnly, SameSite=Lax y Secure sobre HTTPS.
