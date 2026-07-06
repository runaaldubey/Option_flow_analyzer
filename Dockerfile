# Stage 1: Build React Frontend TSX assets
FROM node:20-alpine AS frontend-builder
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

# Stage 2: Create Python FastAPI environment
FROM python:3.10-slim
WORKDIR /app

# Install system utilities if needed
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    libpq-dev \
    && rm -rf /var/lib/apt/lists/*

# Install python dependencies
COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Copy backend codebase
COPY . .

# Copy built frontend assets from Stage 1 into the static dist folder
COPY --from=frontend-builder /app/frontend/dist ./frontend/dist

# Expose backend port
EXPOSE 8000

# Set environment defaults
ENV HOST=0.0.0.0
ENV PORT=8000

# Run entrypoint script
CMD ["python", "run.py"]
