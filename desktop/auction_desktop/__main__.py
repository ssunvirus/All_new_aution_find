from .gui import create_window


def main():
    app, window = create_window()
    window.show()
    return app.exec()


if __name__ == '__main__':
    raise SystemExit(main())
