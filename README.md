# rentwave-backend
Backend для RentWave, онлайн-маркетплейса для аренды оборудования.

## Установка
Для установки рекомендуется использовать образ Fedora 45 (контейнер или виртуальную машину). Эта инструкция по установке - для Fedora 45.

### Установка PostgreSQL
Установите пакеты:
```bash
sudo dnf install postgresql-server postgresql-server
```

Включите демон сервера:
```bash
sudo systemctl enable postgresql
```

Инициализируйте базу данных:
```bash
sudo postgresql-setup --initdb --unit postgresql
```

Запустите сервер:
```bash
sudo systemctl start postgresql
```

### Создание базы данных PostgreSQL
Создать базу данных можно и через pgAdmin4, но через терминал это будет быстрее.

Запустите утилиту psql от имени пользователя postgres (он был создан на этапе установки):
```bash
sudo -u postgres psql
```

Создайте пользователя и его базу данных:

```sql
postgres=# CREATE USER rentwave WITH PASSWORD 'ZBZx1Bw6WmRknvujxRuz5P8yFaz2dEcs';
postgres=# CREATE DATABASE rentwavedb OWNER rentwave;
```

Выйдите из psql через Ctrl + D.

### Настройка рабочего окружения

Установите pip:
```bash
sudo dnf install pip
```

Создайте виртуальное окружение и войдите в него:
```bash
python -m venv .venv
source .venv/bin/activate
```

Установите следующие пакеты:
```bash
pip install email_validator fastapi itsdangerous psycopg uvicorn
```

### Запуск сервера
Запустите сервер:
```bash
uvicorn main:app --reload
```

По умолчанию сервер разворачивается на ```localhost:8000```.

Для доступа к Swagger-документации перейдите на ```localhost:8000/docs```.