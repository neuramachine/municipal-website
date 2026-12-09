  // Financial reports can identify a year without naming a meeting date.
  // Display that precision and use interval overlap for existing date filters.
  const researchDateBounds = date => {
    if (/^\d{4}$/.test(date || '')) return [date + '-01-01', date + '-12-31'];
    if (/^\d{4}-\d{2}$/.test(date || '')) {
      const [year, month] = date.split('-').map(Number);
      const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
      return [date + '-01', date + '-' + String(last).padStart(2, '0')];
    }
    return [date || '', date || ''];
  };
  const researchInDates = (date, from, to) => {
    if (!date) return !from && !to;
    const [first, last] = researchDateBounds(date);
    return (!from || last >= from) && (!to || first <= to);
  };
  // A blank source date stays null in the evidence. Sorting must accept it
  // instead of substituting a submission deadline or inventing a date.
  const researchCompareDates = (left, right) => String(left ?? '').localeCompare(String(right ?? ''));
