# Starts our service (service/server.py) on port 8000, as INTERFACE.md section 1 requires.
FROM python:3.12-slim

WORKDIR /app
COPY planner/requirements.txt planner/requirements.txt
COPY service/requirements.txt service/requirements.txt
RUN pip install --no-cache-dir -r planner/requirements.txt -r service/requirements.txt
COPY . .

# The final test sets these two variables and mounts the database folder.
ENV DB_PATH=/app/data/db.sqlite
ENV PORT=8000
ENV PYTHONUNBUFFERED=1
EXPOSE 8000

CMD ["python", "service/server.py"]
