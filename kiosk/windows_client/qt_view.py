from .qt_view_io import Channel, configure_engine, validate


def run_view():
    channel = Channel()
    try:
        options = validate(channel.read())
        configure_engine(options["software"])
        from .qt_view_runtime import execute

        return execute(channel, options)
    except (OSError, EOFError):
        return 1
    except Exception as error:
        channel.send("failed", reason=type(error).__name__)
        return 1
