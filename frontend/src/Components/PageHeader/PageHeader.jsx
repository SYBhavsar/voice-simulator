import React from 'react';

const PageHeader = ({ 
  title, 
  subtitle, 
  icon, 
  actions,
  className = ''
}) => {
  return (
    <div className={`page-header ${className}`}>
      <div className="flex items-start gap-5">
        {icon && (
          <div className="w-14 h-14 rounded-2xl flex items-center justify-center shrink-0 bg-secondary border border-(--border-default)">
            {React.isValidElement(icon) ? icon : <div dangerouslySetInnerHTML={{ __html: icon }} />}
          </div>
        )}
        <div>
          <h1 className="mb-1">
            {title}
          </h1>
          {subtitle && <p className="text-sm">{subtitle}</p>}
        </div>
      </div>
      {actions && <div className="flex flex-wrap gap-y-4 items-center gap-2">{actions}</div>}
    </div>
  );
};

export default PageHeader;
