# GitHub Actions CI/CD Workflows

## 📋 Overview

This directory contains GitHub Actions workflows for automated testing, security scanning, and deployment.

## 🔄 Workflows

### 1. **CI - Tests and Quality Checks** (`ci.yml`)

Runs on every push and pull request to `main` and `develop` branches.

**Jobs:**
- ✅ **Unit Tests** - Fast tests with no external dependencies (~5min)
- ✅ **Integration Tests** - Tests with PostgreSQL and Redis (~15min)
- 📊 **Code Quality** - Linting, formatting, security checks
- 📈 **Test Coverage** - Coverage reports with Codecov
- 🐳 **Build Validation** - Docker image build test

**Trigger Events:**
```yaml
on:
  push:
    branches: [ main, develop ]
  pull_request:
    branches: [ main, develop ]
  workflow_dispatch:  # Manual trigger
```

**Status Badge:**
```markdown
[![CI](https://github.com/hooni/llm-gateway/actions/workflows/ci.yml/badge.svg)](https://github.com/hooni/llm-gateway/actions/workflows/ci.yml)
```

---

### 2. **CD - Deploy to Environments** (`cd.yml`)

Automated deployment pipeline with environment promotion.

**Deployment Flow:**
```
develop → Development
main → Staging → Production (requires approval)
tags (v*.*.*) → Production
```

**Jobs:**
- 🏗️ **Build & Push** - Build Docker images and push to GitHub Container Registry
- 🔧 **Deploy to Development** - Auto-deploy from `develop` branch
- 🎯 **Deploy to Staging** - Auto-deploy from `main` branch
- 🚀 **Deploy to Production** - Manual approval required or triggered by version tags
- 📢 **Notify** - Send deployment notifications (Slack)

**Environment Configuration:**

| Environment | Branch/Tag | Approval Required | URL |
|-------------|------------|-------------------|-----|
| Development | `develop` | ❌ No | https://dev.llm-gateway.example.com |
| Staging | `main` | ❌ No | https://staging.llm-gateway.example.com |
| Production | `v*.*.*` tags | ✅ Yes | https://llm-gateway.example.com |

**Manual Deployment:**
```bash
# Via GitHub UI
Actions → CD - Deploy to Environments → Run workflow
Select environment: [development|staging|production]
```

---

### 3. **Security Scan** (`security.yml`)

Weekly security scanning and vulnerability detection.

**Scans:**
- 🔍 **CodeQL** - Static code analysis
- 🔒 **Dependency Scan** - Vulnerability checks (Safety, pip-audit)
- 🐳 **Container Scan** - Docker image scanning (Trivy)
- 🔑 **Secret Scan** - Detect leaked secrets (Gitleaks)

**Schedule:**
```yaml
on:
  schedule:
    - cron: '0 0 * * 0'  # Weekly on Sunday
```

---

## 🚀 Quick Start

### Run CI Locally

```bash
# Run unit tests
pytest tests/unit/ -v

# Run integration tests (requires Docker)
docker-compose -f docker-compose.test.yml up -d postgres-test redis-test
pytest tests/integration/ -v
docker-compose -f docker-compose.test.yml down -v
```

### Manual Workflow Triggers

1. Go to **Actions** tab in GitHub
2. Select the workflow
3. Click **Run workflow**
4. Choose branch and options

---

## 🔧 Configuration

### Required Secrets

Add these secrets in **Settings → Secrets and variables → Actions**:

| Secret | Description | Required For |
|--------|-------------|--------------|
| `CODECOV_TOKEN` | Codecov upload token | Coverage reports |
| `SLACK_WEBHOOK_URL` | Slack webhook for notifications | Deployment alerts |
| `GHCR_TOKEN` | GitHub Container Registry token | Docker push (auto-generated) |

### Environment Variables

Set in workflow files or GitHub Environments:

```yaml
env:
  PYTHON_VERSION: '3.11'
  REGISTRY: ghcr.io
  IMAGE_NAME: ${{ github.repository }}
```

---

## 📊 Test Results

### Unit Tests
- **83 tests** passing
- **Execution time:** ~0.27 seconds
- **No external dependencies**

### Integration Tests
- **17 tests** passing
- **Execution time:** ~6.8 seconds
- **Requires:** PostgreSQL, Redis

### Total Coverage
- **100 tests** (83 unit + 17 integration)
- **Target coverage:** 80%+

---

## 🎯 Best Practices

### 1. Pre-commit Hooks

Install pre-commit hooks to catch issues early:

```bash
pip install pre-commit
pre-commit install
```

### 2. Branch Protection

Recommended settings for `main` branch:
- ✅ Require pull request reviews (1 approval)
- ✅ Require status checks (CI must pass)
- ✅ Require branches to be up to date
- ✅ Include administrators

### 3. Release Process

```bash
# 1. Create and push tag
git tag -a v1.0.0 -m "Release v1.0.0"
git push origin v1.0.0

# 2. CD workflow automatically deploys to production
# 3. GitHub Release is created automatically
```

---

## 🐛 Troubleshooting

### CI Failing?

**Check common issues:**
1. Tests failing locally?
   ```bash
   pytest tests/unit/ -v --tb=short
   ```
2. Services not healthy?
   ```bash
   docker-compose -f docker-compose.test.yml ps
   ```
3. Cache issues?
   - Clear GitHub Actions cache
   - Delete `.pytest_cache/` locally

### Deployment Failing?

1. Check environment secrets are set
2. Verify Docker image was pushed successfully
3. Review deployment logs in Actions tab

### Coverage Upload Failing?

- Verify `CODECOV_TOKEN` secret is set
- Check Codecov service status
- Workflow continues even if upload fails (`continue-on-error: true`)

---

## 📈 Metrics & Monitoring

### Workflow Performance

Monitor workflow execution times:
- Unit Tests: Target < 5min
- Integration Tests: Target < 15min
- Build & Push: Target < 10min

### Success Rate

Track workflow success rate in **Insights → Actions**:
- Target: > 95% success rate
- Monitor flaky tests

---

## 🔄 Workflow Updates

### Modify Workflows

1. Edit `.github/workflows/*.yml`
2. Test locally with [act](https://github.com/nektos/act):
   ```bash
   act -l  # List workflows
   act push  # Simulate push event
   ```
3. Commit and push changes
4. Monitor workflow run in Actions tab

### Add New Workflow

1. Create new YAML file in `.github/workflows/`
2. Define triggers, jobs, and steps
3. Test thoroughly
4. Document in this README

---

## 📚 Resources

- [GitHub Actions Documentation](https://docs.github.com/en/actions)
- [Workflow Syntax](https://docs.github.com/en/actions/reference/workflow-syntax-for-github-actions)
- [Marketplace Actions](https://github.com/marketplace?type=actions)
- [act - Local Testing](https://github.com/nektos/act)

---

## 📝 Changelog

| Date | Change | Author |
|------|--------|--------|
| 2026-04-08 | Initial CI/CD pipeline setup | Claude |
| 2026-04-08 | Added security scanning | Claude |

---

**Questions?** Open an issue or contact the DevOps team.
