FROM python:3.12-slim
WORKDIR /pharma

COPY pyproject.toml README.md .env.example ./
COPY src ./src
COPY data/research ./data/research
COPY evals ./evals
COPY tests ./tests

ENV PYTHONUNBUFFERED=1
ENV PYTHONPATH=/pharma
ENV WEB_HOST=0.0.0.0
ENV WEB_PORT=8080
ENV LLM_PROVIDER=mock

RUN python -m src.data_pipeline.init_db

EXPOSE 8080

ENTRYPOINT []
CMD ["python", "-m", "src.web.server"]
