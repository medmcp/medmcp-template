"""Code every MedMCP stack shares byte-for-byte with the MedMCP stack template.

This package has the same path and content in every stack repo; it is listed in
``scripts/shared-files.txt`` and kept in step by ``scripts/sync-from-template.sh``.
Change it in the template repository, never in a stack. Standard library only.
(No file here names the template package: ``scripts/rename.sh`` would rewrite
that name in a new stack and the copies would drift.)

Modules:
    outputs: where a stack writes its results, the JSON sidecar every derived file
        gets, the workspace path guard and the workspace state folder.
"""
