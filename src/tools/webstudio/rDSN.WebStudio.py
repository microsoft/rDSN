import argparse
import sys


def main():
    if sys.version_info < (3, 12):
        raise SystemExit('WebStudio requires Python 3.12 or later.')
    parser = argparse.ArgumentParser(description='Start rDSN WebStudio.')
    parser.add_argument('port', type=int, nargs='?', default=8088, help='HTTP port (default: 8088)')
    args = parser.parse_args()

    from app_package.WebStudioApp import start_http_server

    print(f'rDSN WebStudio running at port {args.port}', flush=True)
    start_http_server(args.port)


if __name__ == '__main__':
    main()

