---
title: Privacy policy
description: What the BeePub app and server store, where it is kept, and who it is sent to.
---

Effective December 20, 2026.

This policy of the BeePub project ("we") covers the BeePub app for iPhone and
iPad, the BeePub server software, the demo at demo.beepub.app and this website.

## In short

- **The app and the server software do not send your data to us.** They contain
  no ads, no analytics and no tracking.
- Your books, highlights and reading progress are kept on your device and on the
  BeePub server you choose to use. Servers are set up by users themselves, and
  whoever runs one is responsible for the data on it.
- We run two things ourselves, the demo and this website. What they handle is
  described below.

## The app

### Kept on your device

- Books you add or download, with their covers
- Reading progress, reading time, highlights, notes, recent searches and
  settings
- The address of your server, your username, and what keeps you signed in
- The address, username and password of any OPDS catalog you add
- The address, username and password hash of a KOReader sync server, if you set
  one up
- Random identifiers made by the app to tell your devices apart when they sync.
  They are not advertising identifiers.

Signing out or changing server does not remove these from the device. Deleting
the app does. They may be part of the device's iCloud or computer backup,
depending on your settings.

### Sent from your device

The app connects to:

- **The BeePub server you enter**, with your sign-in, reading progress, reading
  time, highlights, notes, searches, books you upload and changes you make to
  your library
- **OPDS catalogs you add**, and the sites their books and covers are on, to
  browse and download
- **The KOReader sync server you set up**, with your username and password hash,
  reading progress, a fingerprint of the book's file, and a device name and
  identifier
- **Book data sources**, when you look for book details or a cover: the covers
  found are loaded from the bookstore or site they are on
- **GitHub**, when an admin opens the settings page, to ask for the latest
  BeePub version. No account or library data is sent.

As with any connection, these sites can see your IP address.

Opening a book loads nothing from the internet, even if the book refers to
pictures or fonts there. Links you tap open outside the app's reader.

If you use the app without a server and set up no catalog or sync server, your
books and reading data are not sent anywhere.

The app does not ask for your location or contacts.

### Apple

Apple handles the download of the app under its own privacy policy. If you have
agreed in iOS to share crash and usage data with app developers, Apple may give
us reports from it. You can turn this off in the settings of iOS.

## BeePub servers

BeePub servers are set up and run by users, **not by us**. We offer no hosting
and have no access to these servers or the data on them. The only one we run is
[the demo](#the-demo), for trying BeePub out.

A BeePub server stores what it needs to run a library:

- Your username and a hash of your password
- For each sign-in, the dates and the name of the browser or app; the names and
  hashes of API tokens; the names and identifiers of devices that sync
- Books, and which of them you uploaded
- Reading status, progress, time and goals, highlights, notes, ratings,
  favorites and shelves
- If you use these: conversations with the reading companion, illustrations and
  the text they were made from, and reports about a book

Its logs record requests, which can include IP addresses, account identifiers
and search terms.

To see, correct or delete your data,
or to have your account deleted, ask the person who runs the server. Deleting an
account removes its reading data. Books it uploaded, reports, image files, logs
and backups may remain. A highlight you delete is hidden at once, but is kept in
the server's database so that your other devices learn of it.

A server also contacts other services:

- **Book data sources**, such as Google Books, Open Library and online
  bookstores, with the title, author or ISBN of a book. They are on from the
  start and are asked when a book is added; an admin can turn them off.
- **An AI provider**, only if an admin sets one up. Depending on the features
  used, it receives book details, text and pictures from books, text you select,
  your searches, and your questions with the conversation so far. The provider's
  own terms apply.
- **OPDS catalogs** an admin adds

Other apps you connect to a server, such as an e-reader or an AI assistant with
an API token, receive what they ask for within your access.

## The demo

We run demo.beepub.app for trying BeePub out. Everyone shares one account, so
others can see what you enter. Do not enter anything private. Everything entered
is erased every 6 hours, and AI features are off.

It uses cookies to keep you signed in and to remember your language. Its logs
record requests and are deleted when we update the demo. Traffic passes through
Cloudflare, which processes IP addresses and other technical data to deliver and
protect the site.

## This website

This website sets no cookies of its own. Your choice of
light or dark, and the state of the menu, are kept in your browser. The site is
hosted by Cloudflare, which processes IP addresses and other technical data to
deliver and protect it.

## Visitor statistics

The demo and this website use Cloudflare Web Analytics to count visits: the pages
viewed, the site a visitor came from, the country or region, the type of browser
and device, and how fast pages load. We use this only to see how the sites are
used and to improve them.

It uses no cookies and stores nothing in your browser. The IP address received
along the way is not kept, [according to Cloudflare](https://developers.cloudflare.com/speed/observatory/rum-beacon/).

The app and the server software do not contain it.

## Children

BeePub is not directed at children, and we do not knowingly collect personal
data from them.

## Changes

We will post changes on this page and change the date at the top. Earlier
versions are in the
[history of this page](https://github.com/oalieno/beepub/commits/main/docs/src/content/docs/privacy.md).

## Contact

BeePub is an open-source project maintained by oalieno. For questions about this
policy, write to [support@beepub.app](mailto:support@beepub.app).

When you write to us, we receive your email address and what you write, and use
them only to answer and deal with your question. The message is forwarded by
Cloudflare and kept in the email service we use. You can ask us to delete it at
any time.

You can also open an issue on
[GitHub](https://github.com/oalieno/beepub/issues). Issues are public, so leave
out personal information.
