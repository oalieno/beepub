---
title: E-readers and OPDS
description: Browse and download BeePub's books from KOReader and other apps, sync reading progress, and use OPDS catalogs and a KOReader sync server in the app.
---

A BeePub server is an OPDS catalog and a KOReader sync server. Both use your
BeePub username and password. Their addresses are BeePub's own address followed by
`/opds` or `/kosync`:

- OPDS catalog: `https://reader.example.com/opds`
- KOReader sync server: `https://reader.example.com/kosync`

You can copy yours from **Profile → Connect an e-reader**. If they show
`localhost`, use the server's address instead, for example
`http://192.168.1.10/opds`.

## Browse and download books

Any reading app that supports OPDS 1.2 with a username and password can browse,
search and download books. In KOReader:

1. In the file browser, open the top menu and choose **Search → OPDS catalog**.
2. Tap the icon in the top left corner to add a catalog. Enter the address of the
   OPDS catalog above, with your username and password.
3. Open the new catalog, then choose a book to download.

About the contents of the catalog:

- It lists the libraries the account can access. Physical books are not
  included.
- Downloads are EPUB files, or PDF for books that are PDFs. For books uploaded in
  another format, such as MOBI or CBZ, it is the EPUB BeePub made from them.
- Downloading needs the **Download EPUBs** permission. It is on by default, and
  an admin can change it under **Admin → Users**.

## Sync reading progress with KOReader

1. In KOReader, open any book, choose **Tools → Progress sync → Custom sync
   server** from the top menu, and enter the address of the KOReader sync server
   above.
2. In the same menu, choose **Register / Login**, enter your BeePub username and
   password, and tap **Login**.
3. Turn on **Automatically keep documents in sync**. Without it, progress is
   pushed and pulled by hand from the same menu.

The account must already exist in BeePub; KOReader cannot register one. If it was
created with a version before 0.4, sign in to BeePub in a browser once first.

After that:

- KOReader devices share the exact position in a book, even for books that are
  not in BeePub.
- When a book matches a file in BeePub, BeePub shows the progress from the
  e-reader and can jump to that position when you open the book.
- After you read in BeePub, KOReader can continue from the position in BeePub.
- Only the reading position is synced, not highlights or notes.

### How books are matched

KOReader recognizes a book by the content of its file, not by its title. Progress
is matched only when the e-reader and BeePub have the same file, so download
books from BeePub's OPDS catalog.

A book is not matched when:

- The file on the e-reader comes from somewhere else, even if it is the same book
- The e-reader has the original MOBI or AZW3 file, for example, and not the EPUB
  BeePub made from it
- One of the two files has changed since the download, for example because the
  book was converted to Traditional Chinese in BeePub or edited in Calibre;
  download it again
- **Document matching method** in KOReader is set to the file name

## After changing your password

When you change your BeePub password, or an admin resets it, enter the new one in
the e-reader too, for both the OPDS catalog and progress sync. The old password
stops working at once.

## Import books from other catalogs

A BeePub server can also connect to other OPDS catalogs, such as calibre-web, and
import their books into a library:

1. An admin opens **Catalogs**, selects **Add catalog** and enters the **Feed
   URL**, with a username and password if the catalog needs them.
2. Open the new catalog, choose a library under **Import into**, then choose the
   books to import.

Everyone on the server can browse these catalogs. Importing needs the **Upload
EPUBs** permission. The formats are the same as for uploads: EPUB, PDF, MOBI,
AZW3, FB2, TXT, CBZ, CBR and CB7.

### Accounts

The username and password you save with a catalog are in effect lent to everyone
on the server: they all browse the catalog with that account. Use an account with
as few rights as possible, not an administrator's. To readers, BeePub shows only
that the catalog signs in, not as whom.

Some servers, such as Kavita, put a key in the feed URL instead. Everyone who can
browse the catalog can see such a key.

If you change a catalog to another address, enter its password again.

### Catalogs on your own network

By default the server connects to public addresses only. When you save a catalog
on your own network, such as calibre-web on your NAS, BeePub asks you first:
select **Allow and save**, and its host is added to the list under **Admin →
Settings → Private network**. The same button is on the page of a catalog that is
blocked. See [Connections to your own network](/reverse-proxy/#connections-to-your-own-network).

If a catalog redirects the server to another host on the private network, BeePub
names that host. Allow it only if you know it, or enter the new address as the
feed URL if the catalog has moved there.

## The app without a server

The [BeePub app for iPhone and iPad](https://apps.apple.com/app/id6761373782) can be used on its own. Choose
**This device**: books are then kept on the device, and you can add OPDS catalogs
and connect to a KOReader sync server.

When the app is connected to a BeePub server, that server syncs your progress and
none of this is needed.

### Add an OPDS catalog

1. Open **Settings → Catalogs** and select **Add catalog**.
2. Enter the **Feed URL**, with a username and password if the catalog needs
   them.
3. Save, open the catalog, and choose the books to download to the device.

The app can download only the EPUB files in a catalog.

### Connect to a KOReader sync server

1. Open **Settings → Progress sync**.
2. Enter the **Server URL**, username and password. The address already there is
   KOReader's public server. For a BeePub server, enter its address followed by
   `/kosync`, and your BeePub account.
3. Select **Log in**, or **Register** if you use the public server and have no
   account there yet.

The app syncs when you open and close a book. If you set **Automatic sync** to
**Manual**, use **Pull** and **Push** in the reader settings instead.

The file on the device must be the same as the one on the e-reader here too. See
[How books are matched](#how-books-are-matched).

### Addresses with http://

An `http://` address works on your local network only: an IP address such as
`http://192.168.1.10`, or a name that ends in `.local`. Names with other endings,
such as `nas.lan`, do not work; use the IP address. From outside, use an
`https://` address.
