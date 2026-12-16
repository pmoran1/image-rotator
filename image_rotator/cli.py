"""The `image-rotator` command."""
import argparse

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
    project.remember()
    if args.command == 'rotate':
        from image_rotator.rotation import workflow
        if args.save:
            if args.model:
                raise SystemExit('Run without --save to check the photos with another model first.')
            return workflow.save(project, args.confidence)
        workflow.scan(project, args.model, args.confidence)
    else:
        from image_rotator.duplicates import workflow
        if args.save:
            return workflow.save(project)
        workflow.scan(project, again=args.rescan)
    from image_rotator.shared.review_server import run
    run(workflow.make_server(project, args.port), open_browser=not args.no_browser)


if __name__ == '__main__':
    main()
