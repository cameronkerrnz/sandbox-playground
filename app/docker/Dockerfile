# Minimal sandbox image for the jail playground demo.
#
# Supports both PhantomJS (x86_64 only) and Playwright (all arches).
# Image size: ~250MB with Playwright, ~120MB without.

FROM debian:bookworm-slim

ARG TARGETARCH

# Runtime dependencies
RUN apt-get update -qq && \
    apt-get install -y -qq --no-install-recommends \
        # Shell and core utilities (needed by bats)
        bash \
        coreutils \
        grep \
        sed \
        findutils \
        hostname \
        # Networking tools (needed by confinement tests)
        curl \
        ca-certificates \
        netcat-openbsd \
        iproute2 \
        # Archive tools
        bzip2 \
        # Shared runtime libraries
        libfontconfig1 \
        libfreetype6 \
        libjpeg62-turbo \
        libpng16-16 \
        libssl3 \
        zlib1g \
        fonts-dejavu-core \
        # Playwright/Chromium dependencies
        libnss3 \
        libatk1.0-0 \
        libatk-bridge2.0-0 \
        libcups2 \
        libdrm2 \
        libxkbcommon0 \
        libxcomposite1 \
        libxdamage1 \
        libxrandr2 \
        libgbm1 \
        libpango-1.0-0 \
        libasound2 \
        libx11-xcb1 \
        libxshmfence1 \
        libxfixes3 \
    && rm -rf /var/lib/apt/lists/*

# Install bats-core
RUN curl -sL https://github.com/bats-core/bats-core/archive/refs/tags/v1.9.0.tar.gz \
        | tar xz -C /tmp && \
    /tmp/bats-core-1.9.0/install.sh /usr/local && \
    rm -rf /tmp/bats-core-*

# Install Node.js (for Playwright)
RUN curl -fsSL https://deb.nodesource.com/setup_20.x | bash - && \
    apt-get install -y -qq --no-install-recommends nodejs && \
    rm -rf /var/lib/apt/lists/*

# Install Playwright + Chromium
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/playwright-browsers
RUN npm install -g playwright && \
    npx playwright install chromium && \
    npm cache clean --force

# Install PhantomJS (x86_64 only)
RUN if [ "$TARGETARCH" = "amd64" ]; then \
      curl -sL https://bitbucket.org/ariya/phantomjs/downloads/phantomjs-2.1.1-linux-x86_64.tar.bz2 \
          | tar xj -C /usr/local/share && \
      ln -s /usr/local/share/phantomjs-2.1.1-linux-x86_64/bin/phantomjs /usr/local/bin/phantomjs; \
    fi

# Unprivileged user and mount points
RUN useradd -r -s /bin/bash -d /sandbox sandbox && \
    mkdir -p /sandbox_tests /sandbox_output /var/www/sandbox_app/sandbox_app/static && \
    chown sandbox:sandbox /sandbox_tests /sandbox_output

USER sandbox
WORKDIR /sandbox_tests
