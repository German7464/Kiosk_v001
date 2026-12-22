# Project Context

This page describes the published .14 baseline. For upcoming clients, independent interface updates and delivery checks, see the [active plan](../PLANS.md) and [verified progress](PROGRESS.md).

## Purpose

SCREEN AXIS is a local Windows-hosted server for publishing photo posts and stories to kiosk, TV and preview browsers. See the [current scenario map](README.md) for implementation and verification.

## Target Devices

- Touch kiosks
- Smart TV screens
- Preview screens
- Admin workstation browser

## Main Routes

See the [web route map](WEB.md#route-map) for the public screens and the five admin areas. Browser refreshes use the [public API](../kiosk/features/api/README.md).

## System Idea

The system runs on a local server. Clients open display routes in a browser and periodically check the content version. Admin changes update the stored content and version so kiosk, TV, and preview clients can refresh without requiring a cloud service.
