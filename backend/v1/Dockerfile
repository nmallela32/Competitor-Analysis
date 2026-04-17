FROM ci/agenticai

# --- Install Playwright ---
# RUN --mount=type=cache,target=/root/.cache/pip,id=pip,sharing=locked \
#     pip install playwright
# RUN --mount=type=cache,target=/root/.cache/playwright,id=playwright,sharing=locked \
#     playwright install --with-deps

WORKDIR /app
COPY src/ ./
COPY topsites.xlsx /app
