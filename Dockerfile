FROM python:3.10-slim

WORKDIR /app

# Install dependencies
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Copy application code
COPY . .

# Expose port 8050
EXPOSE 8050

# Run the Dash app using gunicorn
CMD ["gunicorn", "--bind", "0.0.0.0:8050", "--timeout", "300", "--workers", "2", "main:server"]