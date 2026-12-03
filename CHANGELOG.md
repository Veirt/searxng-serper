# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- An external SearXNG plugin that adds Google web and image results from
  [Serper](https://serper.dev/). It forwards pagination, time-range filters,
  and locale hints.
- The plugin skips Serper when SearXNG SafeSearch is set to Moderate or Strict
  because Serper does not document a SafeSearch option for these endpoints.
