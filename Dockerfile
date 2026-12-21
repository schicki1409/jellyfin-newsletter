FROM python:3.12-slim
WORKDIR /app
COPY newsletter.py .
COPY splashscreen.png .
CMD ["python", "-u", "newsletter.py"]
