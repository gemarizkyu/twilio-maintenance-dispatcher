FROM python:3.12-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

# Tickets are stored under /app/reports (see REPORTS_DIR).
RUN mkdir -p /app/reports

EXPOSE 8080

CMD ["python", "-m", "app.main"]
