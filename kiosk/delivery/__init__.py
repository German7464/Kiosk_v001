"""Opt-in native device delivery; independent of the working Events database."""


def configure_delivery(app):
    root = app.config.get('DEVICE_DELIVERY_ROOT')
    if root is None:
        return
    from .routes import device_delivery, register_admin_routes
    from .state import DeliveryState
    from .transfer import ArtifactTransfers
    app.extensions['device_delivery'] = DeliveryState(root)
    if 'KIOSK_ONBOARDING_PROFILES' in app.config:
        from .onboarding import Onboarding
        app.extensions['device_onboarding'] = Onboarding(
            app.extensions['device_delivery'], app.config['KIOSK_ONBOARDING_PROFILES'],
            app.config.get('KIOSK_ONBOARDING_PEER'))
    app.extensions['device_delivery_transfers'] = ArtifactTransfers()
    app.register_blueprint(device_delivery)
    register_admin_routes(app)
    from .operator import register_operator_routes
    register_operator_routes(app)
    from .device_admin import register_device_admin
    register_device_admin(app)
