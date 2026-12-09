# Linux 서버용 예시 이미지. 브라우저 없이 4개 포맷 모두 생성 (PDF 는 ReportLab 엔진)
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends fonts-nanum fontconfig \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY pyproject.toml README.md ./
COPY reportkit ./reportkit
RUN pip install --no-cache-dir .

COPY examples ./examples
ENTRYPOINT ["reportkit"]
CMD ["render", "examples/monthly_sales/report.yaml", "-d", "examples/monthly_sales/data.json", "-f", "all", "-o", "/out"]
