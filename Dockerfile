FROM python:3.12-slim

WORKDIR /app

# Install dependencies directly
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY app/ ./app/

# Set environment and user
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1
RUN useradd -u 1001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8080

CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080"]