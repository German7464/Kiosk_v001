"""Maintenance journal forwarding and the trusted administrator's diagnostic view."""
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Response, render_template, request

from kiosk.delivery.protocol import encode
from kiosk.diagnostics import DiagnosticStore, install, query_filters, record
from .content import ContentRefused


def utc(stamp):
    return (datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=stamp)).strftime('%Y-%m-%d %H:%M:%S UTC')


def configure(app, group, require_admin, guard):
    outbox = DiagnosticStore(Path(app.config['MAINTENANCE_DATABASE']).with_name('diagnostics-outbox.sqlite'),
                             rows=1024)
    install(app, outbox, group, 'maintenance')

    def forward(stopped):
        while not stopped.is_set():
            delay = 5
            try:
                events = outbox.pending(group)
                if events:
                    result = app.extensions['maintenance_content'].send_diagnostics(group, events)
                    if result.get('accepted') == [event['id'] for event in events]:
                        outbox.acknowledge(group, result['accepted'])
                        delay = 1
                    else:
                        delay = 15
            except (ContentRefused, OSError, sqlite3.Error, ValueError):
                delay = 15
            stopped.wait(delay)

    app.extensions['diagnostic_forward'] = forward

    @app.get('/diagnostics', endpoint='service.diagnostics')
    @guard
    def diagnostics_view():
        require_admin()
        filters = query_filters(request.args)
        export = request.args.get('format') == 'json'
        local_only = False
        try:
            data = app.extensions['maintenance_content'].diagnostic_snapshot(group, filters, export=export)
        except ContentRefused:
            local_only = True
            try:
                data = outbox.snapshot(group, filters, limit=1000 if export else 200)
            except (OSError, sqlite3.Error):
                data = {'events': [], 'incidents': [], 'sources': []}
        if export:
            payload = dict(version=1, group=group, local_only=local_only, **data)
            return Response(encode(payload), mimetype='application/json', headers={
                'Cache-Control': 'no-store', 'Content-Disposition': 'attachment; filename="kiosk-diagnostics.json"',
            })
        response = app.make_response(render_template('diagnostics.html', data=data, filters=filters,
                                    local_only=local_only, utc=utc,
                                    levels=('info', 'warning', 'error', 'critical')))
        response.headers['Cache-Control'] = 'no-store'
        return response


def runtime_failure(app, reason):
    if app is not None:
        record(app, logging.ERROR, 'runtime_failed', reason)
