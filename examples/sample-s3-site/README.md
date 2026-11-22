# PulseBox Desk — Sample S3 Deployable Project

This directory contains a standalone sample static site project designed to be copied into its own throwaway GitHub repository for testing Phase 8 keyless AWS OIDC deployments from PulseBox Desk.

## Structure
- `src/index.html`: Sample static site content.
- `.github/workflows/deploy.yml`: Pinned GitHub Actions workflow triggering strictly via `workflow_dispatch`.
- `infra/oidc-s3.yml`: CloudFormation template deploying the OIDC IAM Role and private S3 bucket.

## Usage
1. Create a separate, throwaway GitHub repository (e.g., `pulsebox-sample-s3`).
2. Copy the contents of this folder into that repository.
3. Follow the instructions in `docs/phase_8_setup.md` to deploy `infra/oidc-s3.yml` and configure repository variables.
