# Original MVP development plan

This historical checklist records the original implementation order. Use the [current scenario map](docs/README.md) for active development.

1. Create initial project documentation.
2. Create the base Flask project structure without feature logic.
3. Add application configuration and local server startup.
4. Add SQLite schema and database access layer.
5. Implement content version tracking and `/api/version`.
6. Implement event CRUD.
7. Implement tag management.
8. Implement system title editing.
9. Implement icon editing.
10. Implement image upload and Pillow compression.
11. Implement kiosk mode at `/kiosk` and `/kiosk/feed`.
12. Implement TV mode at `/tv`.
13. Implement preview mode at `/preview`.
14. Implement admin panel at `/admin`.
15. Add interface translations.
16. Add random delay protection for client refresh.
17. Apply the visual style based on the prototype.
18. Add Waitress startup support.
19. Add PyInstaller EXE build.
20. Perform MVP verification and documentation cleanup.
