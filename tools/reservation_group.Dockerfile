FROM rockchin/langbot:v4.12.1
RUN uv pip install --python /app/.venv/bin/python PyMySQL==1.2.0 openpyxl==3.1.5
