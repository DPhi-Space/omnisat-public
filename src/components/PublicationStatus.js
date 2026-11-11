import React from 'react';
import status from '../../.publication/status.json';
export default function PublicationStatus() {
  return <pre><code>{JSON.stringify(status, null, 2)}</code></pre>;
}
