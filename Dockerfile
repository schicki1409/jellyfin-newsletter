FROM python:3.12-slim
WORKDIR /app
COPY newsletter.py .
CMD ["python", "-u", "newsletter.py"]
