"""How much a request may send.

A request's body is read, and a JSON one built into objects, before the
route it is for gets to say anything about it, so the size is what has to
be bounded. ``DEFAULT`` holds for every route (main.py); one that needs
another size names it (``max_body_size=``) from the list here.

nginx keeps limits of its own (nginx/nginx.conf), because it writes a
body to disk before the backend hears of the request — all but the
larger ones, which it hands on as they come in. Its limits are a little
higher than these on purpose: the answer should be the backend's, which
the app can read — nginx's own has no CORS headers, and the app takes
that for a server it cannot reach. Change the two together, and add a
route that may be sent more than ``DEFAULT`` to nginx's list.
"""

from app.services.storage import MAX_UPLOAD_SIZE

KB = 1024
MB = 1024 * KB

# The largest ordinary request is the library table's: 500 books given
# new titles at once, up to about 0.8 MB.
DEFAULT = 1 * MB

# Signing in, and KOReader's progress sync: a name, a password, a place
# in a book. Anyone may send these, signed in or not.
SMALL = 16 * KB

# All of a device's highlights in one book, deleted ones included: up to
# 5,000, each under 1 KB plus its passage and note. Room to spare: a
# device refused here would not sync that book again.
READING_STATE = 16 * MB

# A cover may be 5 MB (services/storage.py). A photo past that still gets
# in, to be told so in words.
COVER = 20 * MB

# One book, or several in one request, and the form around them.
UPLOAD = MAX_UPLOAD_SIZE + 1 * MB
