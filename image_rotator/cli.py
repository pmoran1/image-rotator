"""The `image-rotator` command."""
import argparse
from time import monotonic
from uuid import uuid4

from image_rotator.project import Project, photos_in


def parse(argv=None):
    parser = argparse.ArgumentParser(
        prog='image-rotator',
        description='Turn scanned photos the right way up and remove duplicate scans. '
                    'PROJECT is a folder for results and answers. Photos are read from --photos FOLDER, '
                    'or PROJECT/originals, and are never changed.')
    commands = parser.add_subparsers(dest='command', required=True, metavar='COMMAND')

    download = commands.add_parser('download', help='optional: copy a Google Drive folder into PROJECT/originals')
    download.add_argument('project')
    download.add_argument('--drive-folder', required=True, help='name of the folder in Google Drive')

    rotate = commands.add_parser('rotate', help='check which way up each photo is, then review in the browser')
    rotate.add_argument('--model', help='a built-in model name or a model .json file (remembered per project)')
    rotate.add_argument('--confidence', type=float, help='guesses below this wait for your review (0-1)')
    rotate.add_argument('--members', help='JSON list of relative Photo paths for a new project')
    rotate.add_argument('--scan-only', action='store_true', help='analyse and save the report without opening review')
    rotate.add_argument('--publish', action='store_true', help='release a reviewed batch')
    rotate.add_argument('--export', help='fresh destination for verified copies when publishing')
    rotate.add_argument('--include-held', action='store_true', help='include unresolved Photos as exact copies')
    duplicates = commands.add_parser('duplicates', help='find repeat scans, then review them in the browser')
    duplicates.add_argument('--rescan', action='store_true', help='search again; your answers are kept')
    for command, result in ((rotate, 'rotated'), (duplicates, 'unique')):
        command.add_argument('project')
        command.add_argument('--photos', metavar='FOLDER',
                             help='read photos from this folder, where they are (remembered per project)')
        command.add_argument('--save', action='store_true', help=f'write the result to PROJECT/{result}')
        command.add_argument('--port', type=int, default=0, help='port for the review page (default: any free one)')
        command.add_argument('--no-browser', action='store_true', help='do not open the review page for me')
    return parser.parse_args(argv)


def main(argv=None):
    args = parse(argv)
    project = Project(args.project, getattr(args, 'photos', None))
    # Imported here so that --help is instant.
    if args.command == 'download':
        if project.external:
            raise SystemExit(f'This project reads {project.originals}. Download into another project.')
        from image_rotator import drive
        return drive.download(project.originals, args.drive_folder)
    if not project.originals.is_dir() or not photos_in(project.originals):
        if project.external:
            raise SystemExit(f'No JPEG or PNG photos found in {project.originals}')
        raise SystemExit(f'Add --photos FOLDER, or put JPEG or PNG photos in {project.originals}')
    if args.command == 'rotate':
        return rotate_project(args, project)
    project.remember()
    from image_rotator.duplicates import workflow
    if args.save:
        return workflow.save(project)
    workflow.scan(project, again=args.rescan)
    from image_rotator.shared.review_server import run
    run(workflow.make_server(project, args.port), open_browser=not args.no_browser)


def rotate_project(args, project):
    from image_rotator.rotation import workflow
    from image_rotator.shared.batch import atomic_json, project_lock, read_json
    from image_rotator.shared.review_server import run

    if sum((args.save, args.publish, args.scan_only)) > 1:
        raise SystemExit('Choose only one of --save, --publish and --scan-only.')
    if (args.export or args.include_held) and not args.publish:
        raise SystemExit('--export and --include-held require --publish.')
    if (args.save or args.publish) and args.model:
        raise SystemExit('Run analysis first to check the Photos with another model.')
    if args.include_held and not args.export:
        raise SystemExit('--include-held requires a fresh --export destination.')
    if args.confidence is not None and not 0 <= args.confidence <= 1:
        raise SystemExit('--confidence must be between zero and one.')
    if args.publish and args.confidence is not None:
        raise SystemExit('Review the new confidence threshold before publishing.')

    work = project.rotation_data
    started = monotonic()
    with project_lock(project.root):
        project = Project(args.project, args.photos)
        project.remember()
        status_file = work / 'status.json'
        prior = read_json(status_file, {})
        attempt = prior.get('attempt_id') or uuid4().hex

        def status(state, phase, **fields):
            atomic_json(status_file, {'version': 1, 'producer': 'image-rotator', 'attempt_id': attempt,
                                      'state': state, 'phase': phase, 'elapsed_seconds': monotonic() - started,
                                      'resume': str(project.root), 'report': str(work / 'report.json'), **fields})

        try:
            workflow.selection(project, args.members)
            if args.save:
                return workflow.save(project, args.confidence)
            if args.publish:
                status('running', 'export')
                publication = workflow.publish(project, args.export, args.include_held)
                status('complete', 'published', publication=str(publication))
                return
            status('running', 'analysis')
            report = workflow.scan(project, args.model, args.confidence,
                                   progress=lambda done, total: status('running', 'analysis',
                                                                       counts={'processed': done, 'selected': total}))
            if args.scan_only:
                status('waiting_for_review', 'review', counts=report['counts'])
                return
            server = workflow.make_server(project, args.port)
            url = f'http://127.0.0.1:{server.server_address[1]}'
            status('waiting_for_review', 'review', review_url=url, counts=report['counts'])
            try:
                run(server, open_browser=not args.no_browser)
            finally:
                status('waiting_for_review', 'review', counts=report['counts'])
        except (Exception, SystemExit) as error:
            status('failed', 'release' if args.publish else 'analysis', error=str(error))
            raise


if __name__ == '__main__':
    main()
