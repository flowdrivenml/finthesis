# A notebook will not open

| What you see | Cause | Fix |
| --- | --- | --- |
| Run ./install.sh without --minimal to install marimo. | The minimal install has no editor | Run the installer again without `--minimal` |
| Notebook in use. Save work and stop its editors before changing files. | An editor still holds the file | Save, then stop that editor |
| Select an existing, regular project notebook. | The file was moved, deleted or replaced by a link | Refresh **Notebooks** and choose it again |
| An editor did not start. Check the selected environment and retry. | The Python environment has a problem | Check the environment, then retry |

If none of these match, ask Studio what it can see:

```bash
ft studio doctor
```

## Check that it worked

Open the notebook again. Opening runs no cells, so run its setup cell before you rely on it.

## Related

- [Environments](../research/environments.md)
- [Studio](../workflows/studio.md)
