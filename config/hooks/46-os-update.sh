#!/bin/sh
# Huginn OS updates itself (apps/huginn_osupdate.py): the timer that looks for a newer version and gets it ready,
# the start-up service that puts a ready one in place before the sign-in screen, and the one that moves to the next
# Ubuntu release when someone chose it (system-update.target: apps/huginn_release.py).
# On update: run
set -e
systemctl enable huginn-os-update.timer huginn-os-update-apply.service huginn-os-move.service
