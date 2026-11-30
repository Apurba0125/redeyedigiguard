// CloudFront Function "redeyedigiguard-viewer" (viewer request, cloudfront-js-2.0)
// 1. redeyedigiguard.com -> https://www.redeyedigiguard.com (same as before)
// 2. tells Django which public domain the visitor used (the server itself is reached
//    as origin.redeyedigiguard.com), so links and security checks use www.redeyedigiguard.com
function handler(event) {
  var req = event.request;
  var host = (req.headers.host && req.headers.host.value || '').toLowerCase();
  if (host === 'redeyedigiguard.com') {
    return { statusCode: 301, statusDescription: 'Moved Permanently',
      headers: { location: { value: 'https://www.redeyedigiguard.com' + req.uri } } };
  }
  req.headers['x-forwarded-host'] = { value: host };
  return req;
}
