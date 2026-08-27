/* Reveal-on-scroll, staggered within a group so rows arrive in sequence.

   Failure mode this guards against: the page must never be blank. The
   content is visible in CSS by default and only hidden once <html> carries
   .js-anim, and everything below falls back to showing all of it -- when
   motion is reduced, when IntersectionObserver is missing, when the page is
   rendered while hidden (observers do not fire then), and on a plain timeout. */

(function () {
  const root = document.documentElement;
  const items = [...document.querySelectorAll('.reveal')];

  const showAll = () => {
    items.forEach((el) => {
      el.style.transitionDelay = '0ms';
      el.classList.add('in');
    });
  };

  const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  if (reduced || !('IntersectionObserver' in window)) {
    showAll();
    return;
  }

  // A hidden document never generates intersections, so animating would
  // leave the page invisible for as long as it stays hidden.
  if (document.visibilityState === 'hidden') {
    showAll();
    root.classList.remove('js-anim');
    return;
  }

  const io = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (!entry.isIntersecting) return;

      const el = entry.target;
      const siblings = [...el.parentElement.children]
        .filter((n) => n.classList.contains('reveal'));
      const i = Math.max(0, siblings.indexOf(el));

      el.style.transitionDelay = Math.min(i * 70, 350) + 'ms';
      el.classList.add('in');
      io.unobserve(el);
    });
  }, { threshold: 0.12, rootMargin: '0px 0px -8% 0px' });

  items.forEach((el) => io.observe(el));

  // Last resort: if anything above the fold is still hidden after a moment,
  // something is wrong with the observer -- show the page regardless.
  setTimeout(() => {
    const stuck = items.filter(
      (el) => !el.classList.contains('in') &&
              el.getBoundingClientRect().top < window.innerHeight);
    if (stuck.length) showAll();
  }, 2000);
})();
