FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY sawm_agent.py .
COPY examples/ ./examples/
ENTRYPOINT ["python", "sawm_agent.py"]
