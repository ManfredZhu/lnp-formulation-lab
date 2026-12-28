# LNP Formulation Lab —— 魔搭创空间 / Docker 部署镜像
#
# 构建上下文为仓库根目录（与魔搭 Space 仓库根目录一致）：
#   docker build -f Web/Dockerfile -t lnp-formulation-lab:1.1.0 .
#   docker run --rm -p 7860:7860 -e FLASK_SECRET_KEY="$(openssl rand -hex 32)" lnp-formulation-lab:1.1.0
#
# 说明：
# - 镜像内保留与仓库一致的相对目录（Web/、最终数据/、机器学习/、提取数据/），
#   所有路径由 config/base.py 相对定位，不依赖宿主绝对路径；
# - 模型/数据/governance/静态资源全部只读固化进行镜像（Immutable Assets）；
# - Web/runtime 仅作容器内临时目录，重启/重建后可丢失，不保存用户配方；
# - 生产环境必须通过平台「密文变量」或 docker -e 注入 FLASK_SECRET_KEY，缺失时拒绝启动。

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=7860 \
    LNP_WEB_ENV=production \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# 1) 依赖固定版本（与本地训练/验证环境一致）
COPY Web/requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

# 2) 代码、治理配置、预计算产物与静态资源（保持仓库相对目录）
COPY Web/app.py /app/Web/app.py
COPY Web/i18n.py /app/Web/i18n.py
COPY Web/i18n_dict.py /app/Web/i18n_dict.py
COPY Web/i18n_notes_en.json.gz /app/Web/i18n_notes_en.json.gz
COPY Web/config /app/Web/config
COPY Web/infrastructure /app/Web/infrastructure
COPY Web/modules /app/Web/modules
COPY Web/schemas /app/Web/schemas
COPY Web/templates /app/Web/templates
COPY Web/static /app/Web/static
COPY Web/governance /app/Web/governance
COPY Web/artifacts /app/Web/artifacts
COPY Web/scripts /app/Web/scripts

# 3) 运行时只读数据与原有 ML 核心（Web 仅通过适配器调用，不重写科研逻辑）
COPY 最终数据/lnp_formulation_v2.csv /app/最终数据/lnp_formulation_v2.csv
COPY 最终数据/formulation_wide.csv /app/最终数据/formulation_wide.csv
COPY 机器学习/core /app/机器学习/core
COPY 机器学习/algorithms /app/机器学习/algorithms
COPY 提取数据/anchors.json /app/提取数据/anchors.json

# 4) 清理构建期缓存与测试/临时目录（不把任何本地状态带进镜像）
RUN rm -rf /app/Web/tests /app/Web/runtime \
    && mkdir -p /app/Web/runtime \
    && find /app -name "__pycache__" -type d -prune -exec rm -rf {} + \
    && find /app -name "*.pyc" -delete

EXPOSE 7860

# 单 Worker + 多线程：限流/任务并发上限在本实例内全局生效；
# 请求均无状态，重启后除临时反馈队列外无需恢复任何状态。
CMD ["sh", "-c", "exec gunicorn --chdir /app/Web --workers 1 --threads 4 --timeout 60 --bind 0.0.0.0:${PORT:-7860} --access-logfile - --error-logfile - app:app"]